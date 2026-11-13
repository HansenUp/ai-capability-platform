"""V24 ToolBroker adapter. No transport, persistence, model or authority cache.

Parent bridge retains current principal/binding checks before and after awaits.
Only a freshly validated signed Console response can enter normalize_tool_result.
"""

from __future__ import annotations

import hashlib
import re
from copy import deepcopy
from functools import wraps
from pathlib import Path

from fastapi import HTTPException
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from ai_contract import builder_human_sources_v1 as sources
from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.execution import builder_staged_intent_tools_v2 as composer
from runtime.execution import builder_staged_tool_policy_v8 as policy
from runtime.execution import builder_tool_intent_v1 as tools
from runtime.quality import tool_evidence
from runtime.state import db

PROFILE = "managed-builder-v24"
CALLBACK_PROTOCOL = "builder-staged-callback-v1"


class AdapterError(ValueError):
    code = "BUILDER_MANAGED_SOURCE_INVALID"


def _invalid():
    raise AdapterError("Managed source or actual tool result changed")


def _safe_rejection(function):
    @wraps(function)
    def call(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except AdapterError:
            raise
        except (ValidationError, ValueError, KeyError, TypeError):
            raise AdapterError("Managed source or actual tool result changed") from None

    return call


@_safe_rejection
def scope_for(binding):
    if type(binding) is not dict or binding.get("agent_version") != PROFILE:
        _invalid()
    bundle = binding.get("source_bundle")
    if type(bundle) is not dict:
        _invalid()
    sources.source_catalog(bundle)
    composer.human.bind_plan_input(bundle, binding["plan_input"])
    s = bundle["scope"]
    if (
        s["tenant_id"] != binding.get("tenant_id")
        or "human:" + s["user_id"] != binding.get("subject")
        or s["session_id"] != binding.get("session_id")
        or bundle["current_turn_id"] != binding.get("turn_id")
    ):
        _invalid()
    return tools.Scope.model_validate(policy.protocol._scope(_body(binding, []))).model_dump()


def _body(binding, previous):
    return policy.ToolDecisionInput(
        plan_input=binding["plan_input"],
        source_bundle=binding["source_bundle"],
        observations=previous,
        trajectory=[],
        step=len(previous),
        remaining_tokens=32768,
        remaining_seconds=1800,
        remaining_native_calls=1,
    )


def _record(binding, previous, record_arguments):
    if type(record_arguments) is not dict:
        _invalid()
    expected = policy.record_requirements(record_arguments, binding["plan_input"], source_bundle=binding["source_bundle"])
    actual = [v["result"] for v in previous if v["tool_name"] == "record_requirements"]
    if len(actual) != 1 or sources.canonical(actual[0]) != sources.canonical(expected):
        _invalid()
    return expected


def quality_profile_available(binding, record):
    """Current candidate structural/environment readiness, never execution permission.

    Calls the original bounded validator including the actual registered harness
    classification. A saved candidate still needs the original fresh quality
    validation and current tool gate; this boolean cannot grant access.
    """
    request = record["record"]["tool_field"]["request"]
    if request["mode"] != "selected" or record["execution"] not in {"chat", "keep"}:
        return False
    baseline = binding["plan_input"].get("baseline")
    config = composer._merge(baseline["config"] if baseline else {}, record["record"]["human_fields"]["fields"]["config_merge"] or {})
    incompatible = {
        "local_generation",
        "synthetic_rag",
        "skills",
        "hooks",
        "discovery",
        "summaries",
        "user_input",
        "parallel_tool_calls",
        "resource_mounts",
        "knowledge",
        "retrieval",
        "rag",
        "pipeline",
        "quality_governed",
        "draft_tools",
        "draft_lifecycle",
    }
    if any(k in config for k in incompatible) or config.get("data_class", "public") != "public":
        return False
    if "quality_tools" in config and config["quality_tools"] != {"policy": tool_evidence.POLICY}:
        return False
    config.update(tools=deepcopy(request["names"]), quality_tools={"policy": tool_evidence.POLICY})
    scope = binding["source_bundle"]["scope"]
    probe = db.AgentVersion(
        agent_id=scope["agent_id"],
        version=scope["version"],
        tenant_id=scope["tenant_id"],
        status="draft",
        system_prompt="",
        model_alias=baseline["model_alias"] if baseline and record["execution"] == "keep" else "default-chat",
        harness=baseline["harness"] if baseline else None,
        config=config,
        retrieval_config=None,
    )
    try:
        return tool_evidence.bounded(probe) is True
    except HTTPException:
        return False


@_safe_rejection
def build_callback_body(binding, call, previous, record_arguments=None, *, call_id):
    """Build the existing signed callback packet from actual Broker inputs."""
    scope_for(binding)
    if type(call_id) is not str or re.fullmatch(r"[a-f0-9]{32}", call_id) is None:
        _invalid()
    policy.check_call(call)
    Draft202012Validator(policy.validation_schema(_body(binding, previous))).validate(call)
    body = {
        "run_id": binding["run_id"],
        "call_id": call_id,
        "definition_digest": binding["definition_digest"],
        "tool_call": deepcopy(call),
        "candidate": None,
        "candidate_rejection": None,
        "compilation_evidence": None,
    }
    name = call["name"]
    if name == "record_requirements":
        result = policy.record_requirements(call["arguments"], binding["plan_input"], source_bundle=binding["source_bundle"])
        body["compilation_evidence"] = {"protocol": CALLBACK_PROTOCOL, "record_result": result}
    elif name in {"discover_tools", "discover_models", "discover_rag", "propose_selection"}:
        record = _record(binding, previous, record_arguments)
        body["compilation_evidence"] = {
            "protocol": CALLBACK_PROTOCOL,
            "record_arguments": deepcopy(record_arguments),
            "record_result": record,
        }
        if name == "propose_selection":
            if record["record"]["tool_field"]["request"]["mode"] == "selected" and not quality_profile_available(binding, record):
                _invalid()
            plan, evidence = policy.compile_observed_intent(
                call["arguments"], binding["plan_input"], previous, source_bundle=binding["source_bundle"]
            )
            if plan.decision != "propose" or plan.draft is None:
                _invalid()
            body["candidate"] = plan.draft.model_dump(mode="json")
            body["compilation_evidence"] = {
                "protocol": "builder-human-tools-proposal-callback-v1",
                "record_arguments": deepcopy(record_arguments),
                "record_result": record,
                "observations": deepcopy(previous),
                "stage_evidence": evidence,
            }
    return body


@_safe_rejection
def normalize_tool_result(binding, call, previous, record_arguments, value, *, local_specs=None):
    """Verify original reply before deriving a Runtime-local observed tool result.

    The Gateway raw catalog SHA is preserved in the normalized observation. The
    new result digest explicitly belongs to the Runtime derivation, not a claim
    that Console emitted the local registry-resolved descriptor.
    """
    scope = scope_for(binding)
    policy.check_call(call)
    expected = {
        "protocol",
        "run_id",
        "session_id",
        "turn_id",
        "tenant_id",
        "subject",
        "definition_digest",
        "tool_name",
        "result",
        "result_digest",
    }
    if type(value) is not dict or set(value) != expected or value["protocol"] != "managed-builder-tool-observation-v1":
        _invalid()
    if (
        any(value[k] != binding[k] for k in ("run_id", "session_id", "turn_id", "tenant_id", "subject", "definition_digest"))
        or value["tool_name"] != call["name"]
    ):
        _invalid()
    if value["result_digest"] != sources.digest(value["result"]):
        _invalid()
    # Static call validation is insufficient for phase/source authorization.
    Draft202012Validator(policy.validation_schema(_body(binding, previous))).validate(call)
    result = value["result"]
    if call["name"] == "read_current_draft":
        if sources.canonical(result) != sources.canonical({"baseline": binding["plan_input"].get("baseline")}):
            _invalid()
    elif call["name"] == "record_requirements":
        expected_record = policy.record_requirements(call["arguments"], binding["plan_input"], source_bundle=binding["source_bundle"])
        if sources.canonical(result) != sources.canonical(expected_record):
            _invalid()
    else:
        record = _record(binding, previous, record_arguments)
        if call["name"] == "discover_tools":
            result = tools.observe_gateway_catalog(
                result,
                expected_scope=scope,
                local_specs=list(LOCAL_TOOLS.values()) if local_specs is None else local_specs,
                quality_profile_available=quality_profile_available(binding, record),
                requested_names=record["record"]["tool_field"]["request"]["names"],
            )
        elif call["name"] == "propose_selection":
            if record["record"]["tool_field"]["request"]["mode"] == "selected" and not quality_profile_available(binding, record):
                _invalid()
            plan, proof = policy.compile_observed_intent(
                call["arguments"], binding["plan_input"], previous, source_bundle=binding["source_bundle"]
            )
            expected_candidate = {
                "candidate": plan.draft.model_dump(mode="json"),
                "candidate_digest": proof["candidate_digest"],
                "confirmable": False,
                "executes_actions": False,
            }
            if sources.canonical(result) != sources.canonical(expected_candidate):
                _invalid()
    output = {**deepcopy(value), "result": result, "result_digest": sources.digest(result)}
    return output


def contract_digest():
    return sources.digest(
        {
            "profile": PROFILE,
            "policy": policy.POLICY,
            "composer": composer.contract_digest(),
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        }
    )
