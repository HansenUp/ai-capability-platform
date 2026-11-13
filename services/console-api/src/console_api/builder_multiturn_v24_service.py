"""Explicit Console v24 source/selector validation; no Runtime production imports.

Current providers, original SQL rows and signed callback identity remain mandatory.
Old v22 source/record validators are unchanged; this module accepts only v24/v8.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass

from fastapi import HTTPException
from jsonschema import Draft202012Validator

from ai_contract import builder_configuration_roles_v2 as roles
from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_model_selector_sources_v1 as selectors
from ai_contract.builder_context_transport import ContextProofUnavailable
from ai_contract.builder_managed_transport import HEADER, tool_payload, verify_packet
from console_api import builder_capabilities as catalogs
from console_api import builder_human_source_reader_v1 as reader
from console_api import builder_managed_client as client
from console_api import builder_model_profiles, builder_rag_candidates_v3, builder_rag_discovery_v3, db
from console_api import builder_multiturn_candidate_v1 as candidate_base
from console_api import builder_multiturn_tool_callbacks_v1 as callback_base
from console_api import builder_planning_context as context
from console_api.auth import Role
from console_api.builder_contracts import DraftPayload, payload_digest
from console_api.capability_catalog import _identity, _token

PROFILE = "managed-builder-v24"
POLICY = "builder-managed-staged-decision-v8"
NATIVE_PROTOCOL = "builder-staged-native-functions-v8"
CALLBACK_PROTOCOL = "builder-staged-callback-v1"
HUMAN_PROTOCOL = "builder-multiturn-human-field-selection-v2"
TOOL_PROTOCOL = "builder-multiturn-human-tool-field-v2"
FIELDS = ("persona", "execution", "config")


@dataclass(frozen=True)
class _VersionProvider:
    profile: str
    policy: str
    native_protocol: str


_V24_PROVIDER = _VersionProvider(PROFILE, POLICY, NATIVE_PROTOCOL)
_V25_PROVIDER = _VersionProvider("managed-builder-v25", "builder-managed-staged-decision-v9", "builder-staged-native-functions-v9")
_ACTIVE_VERSION = ContextVar("builder_multiturn_private_version", default=_V24_PROVIDER)


@contextmanager
def _version_scope(provider):
    """Fixed private adapter only; no HTTP/native field selects this context.

    ContextVar separates concurrent requests, child awaits inherit only the fixed
    server choice, and finally always restores the caller's previous context.
    """
    if provider is not _V25_PROVIDER:
        invalid()
    previous = _ACTIVE_VERSION.set(provider)
    try:
        yield
    finally:
        _ACTIVE_VERSION.reset(previous)


declarations = roles
_ClarificationRequired = callback_base._ClarificationRequired
_tool_request = callback_base._tool_request
_bind_plan_input = callback_base._bind_plan_input
invalid = callback_base.invalid


def _human_catalog(bundle):
    catalog = sources.source_catalog(bundle)
    fields = {key: {"status": "absent", "items": []} for key in FIELDS}
    for source in catalog["items"]:
        scope = roles.intent_scopes(source["message"])
        scope["execution_scope"] = selectors.execution_scope(source["message"])
        for field in FIELDS:
            value = scope[field + "_scope"]
            if value["status"] in {"ambiguous", "malformed"}:
                fields[field]["status"] = value["status"]
                continue
            if value["status"] != "unique":
                continue
            if field == "persona":
                payload = {"span": value["ranges"][0]}
            elif field == "config":
                payload = {"assignment": value["assignment"]}
            else:
                payload = {"execution": value["execution"], "ranges": value["source_ranges"]}
            item = {
                "field": field,
                "source_ref": source["source_ref"],
                "turn_id": source["turn_id"],
                "bundle_digest": catalog["bundle_digest"],
                "source_scope_digest": scope["scope_digest"],
                **payload,
            }
            fields[field]["items"].append({**item, "field_ref": sources.digest(item)[:16]})
    for value in fields.values():
        if value["status"] in {"ambiguous", "malformed"}:
            continue
        value["status"] = "absent" if not value["items"] else "unique" if len(value["items"]) == 1 else "ambiguous"
    refs = [item["field_ref"] for value in fields.values() for item in value["items"]]
    if len(refs) != len(set(refs)):
        raise sources.SourceError("Field reference collision")
    body = {
        "protocol": "builder-multiturn-human-field-catalog-v1",
        "bundle_digest": catalog["bundle_digest"],
        "fields": fields,
        "selection_is_authorization": False,
        "postprocessing_repair": False,
    }
    return {**body, "catalog_digest": sources.digest(body)}


def _human_schema(bundle):
    catalog = _human_catalog(bundle)
    if any(v["status"] in {"ambiguous", "malformed"} for v in catalog["fields"].values()):
        raise _ClarificationRequired("Multiple or malformed human declarations; never choose first/last")
    properties = {
        "protocol": {"const": HUMAN_PROTOCOL, "type": "string"},
        "bundle_digest": {"const": catalog["bundle_digest"], "type": "string"},
        "catalog_digest": {"const": catalog["catalog_digest"], "type": "string"},
    }
    for field, value in catalog["fields"].items():
        properties[field + "_ref"] = {"enum": [value["items"][0]["field_ref"]] if value["status"] == "unique" else [None]}
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _resolve_human(bundle, selection):
    """Resolve exact original spans. Never use assistant content or repair a ref."""
    from jsonschema import Draft202012Validator

    schema = _human_schema(bundle)
    if not Draft202012Validator(schema).is_valid(selection):
        raise sources.SourceError("Human field selection differs from current source")
    catalog = _human_catalog(bundle)
    result = {"persona": None, "execution": None, "config_merge": None}
    provenance = {}
    for field, value in catalog["fields"].items():
        if value["status"] != "unique":
            continue
        item = value["items"][0]
        provenance[field] = deepcopy(item)
        if field == "persona":
            result["persona"] = item["span"]["text"]
        elif field == "execution":
            result["execution"] = item["execution"]
        else:
            assignment = item["assignment"]
            parsed = json.loads(assignment["text"])
            for part in reversed(assignment["path"]):
                parsed = {part: parsed}
            result["config_merge"] = parsed
    body = {
        "protocol": "builder-multiturn-resolved-human-fields-v2",
        "bundle_digest": catalog["bundle_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "fields": result,
        "provenance": provenance,
        "postprocessing_repair": False,
        "executes_actions": False,
        "selection_is_authorization": False,
    }
    return {**body, "resolved_digest": sources.digest(body)}


def _tool_catalog(bundle):
    human = sources.source_catalog(bundle)
    items, blocked = [], []
    declaration_contract = declarations.contract_digest()
    for source in human["items"]:
        declaration = declarations.tool_declaration(source["message"])
        if (
            declaration.get("protocol") != declarations.PROTOCOL
            or declaration.get("source_digest") != hashlib.sha256(source["message"].encode()).hexdigest()
            or declaration.get("selection_is_authorization") is not False
        ):
            raise sources.SourceError("Tool declaration source binding differs")
        status = declaration.get("status")
        if status not in {"absent", "unique", "ambiguous", "malformed"}:
            raise sources.SourceError("Unknown tool declaration status")
        if status in {"ambiguous", "malformed"}:
            blocked.append({"source_ref": source["source_ref"], "turn_id": source["turn_id"], "status": status})
            continue
        parsed = declaration["items"]
        if status == "absent":
            if parsed:
                raise sources.SourceError("Absent tool declaration has data")
            continue
        if type(parsed) is not list or len(parsed) != 1:
            raise sources.SourceError("Unique declaration required")
        span = parsed[0]["span"]
        if (
            type(span) is not dict
            or set(span) != {"start", "end", "text"}
            or type(span["start"]) is not int
            or type(span["end"]) is not int
            or not 0 <= span["start"] < span["end"] <= len(source["message"])
            or span["text"] != source["message"][span["start"] : span["end"]]
        ):
            raise sources.SourceError("Tool declaration original span differs")
        # Same typed Request contract consumed later by the actual tool compiler.
        request = _tool_request(parsed[0]["request"])
        if sources.canonical(request) != sources.canonical(parsed[0]["request"]):
            raise sources.SourceError("Tool request changed during validation")
        item = {
            "bundle_digest": human["bundle_digest"],
            "source_ref": source["source_ref"],
            "turn_id": source["turn_id"],
            "turn_input_digest": source["turn_input_digest"],
            "declaration_contract_digest": declaration_contract,
            "source_digest": declaration["source_digest"],
            "request": request,
            "span": deepcopy(span),
            "span_sha256": hashlib.sha256(span["text"].encode()).hexdigest(),
        }
        items.append({**item, "field_ref": sources.digest(item)[:16]})
    if len({item["field_ref"] for item in items}) != len(items):
        raise sources.SourceError("Short tool field reference collision")
    status = (
        "malformed"
        if any(x["status"] == "malformed" for x in blocked)
        else "ambiguous"
        if blocked or len(items) > 1
        else "unique"
        if items
        else "absent"
    )
    body = {
        "protocol": TOOL_PROTOCOL,
        "bundle_digest": human["bundle_digest"],
        "declaration_contract_digest": declaration_contract,
        "status": status,
        "items": items,
        "blocked_sources": blocked,
        "selection_is_authorization": False,
    }
    return {**body, "catalog_digest": sources.digest(body)}


def _tool_schema(bundle):
    catalog = _tool_catalog(bundle)
    if catalog["status"] in {"ambiguous", "malformed"}:
        raise _ClarificationRequired("Tool declaration needs an explicit human clarification")
    return {
        "type": "object",
        "properties": {
            "protocol": {"const": TOOL_PROTOCOL, "type": "string"},
            "bundle_digest": {"const": catalog["bundle_digest"], "type": "string"},
            "catalog_digest": {"const": catalog["catalog_digest"], "type": "string"},
            "tools_ref": {"enum": [catalog["items"][0]["field_ref"]] if catalog["status"] == "unique" else [None]},
        },
        "required": ["protocol", "bundle_digest", "catalog_digest", "tools_ref"],
        "additionalProperties": False,
    }


def _resolve_tools(bundle, selection):
    if not Draft202012Validator(_tool_schema(bundle)).is_valid(selection):
        raise sources.SourceError("Tool field is not a current exact human reference")
    catalog = _tool_catalog(bundle)
    explicit = catalog["status"] == "unique"
    item = catalog["items"][0] if explicit else None
    body = {
        "protocol": "builder-resolved-human-tool-field-v1",
        "bundle_digest": catalog["bundle_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "explicit": explicit,
        "request": deepcopy(item["request"]) if explicit else {"mode": "keep"},
        "provenance": deepcopy(item),
        "selection_is_authorization": False,
        "postprocessing_repair": False,
        "executes_actions": False,
    }
    return {**body, "resolved_digest": sources.digest(body)}


async def _fresh(sid, tid, body, op):
    async with db.SessionLocal() as session:
        bundle = await reader.read_source_bundle(session, sid, tid, op)
        row = await session.get(db.BuilderConversationTurn, tid, populate_existing=True)
        if row is None or type(row.input) is not dict:
            invalid()
        binding = row.input.get("managed_run")
        plan_input = row.input.get("planner_input")
        if type(binding) is not dict or type(plan_input) is not dict:
            invalid()
        if (
            binding.get("run_id") != body.run_id
            or binding.get("definition_digest") != body.definition_digest
            or type(binding.get("session_revision")) is not int
            or binding["session_revision"] != bundle["scope"]["session_revision"]
            or binding.get("source_bundle_digest") != bundle["bundle_digest"]
            or binding.get("planner_input_digest") != payload_digest(plan_input)
            or binding.get("baseline_digest") != payload_digest(row.input["baseline"])
        ):
            invalid()
        if (
            client.bound_profile(binding) != (_ACTIVE_VERSION.get().profile, _ACTIVE_VERSION.get().policy)
            or client.bound_resource(binding) is None
        ):
            invalid()
        native = client.bound_native(binding)
        if native is None or native.get("native_protocol") != _ACTIVE_VERSION.get().native_protocol:
            invalid()
        _bind_plan_input(bundle, plan_input)
        return {"bundle": bundle, "planner_input": deepcopy(plan_input), "binding": deepcopy(binding)}


def _record_envelope(body, initial, *, discovery=False):
    envelope = body.compilation_evidence
    expected_keys = {"protocol", "record_arguments", "record_result"} if discovery else {"protocol", "record_result"}
    if type(envelope) is not dict or set(envelope) != expected_keys or envelope["protocol"] != CALLBACK_PROTOCOL:
        invalid()
    args = envelope["record_arguments"] if discovery else body.tool_call["arguments"]
    result = reconstruct_record(initial["bundle"], args, initial["planner_input"])
    if sources.canonical(result) != sources.canonical(envelope["record_result"]):
        invalid()
    return result


async def execute_tool_callback(sid, tid, body, request, op):
    """Parent routes only explicit v24 here; this function also verifies HMAC.

    No DB write/CAS occurs in a read-only callback. Fresh state is checked before
    and after every external operation; parent final proposal/save CAS and the
    Runtime actual ordered RunEvent proof remain mandatory independent gates.
    """
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if request.query_params or re.fullmatch(r"[a-f0-9]{32}", tid) is None:
        raise HTTPException(400, "Managed scope overrides are not accepted")
    call = body.tool_call
    if (
        type(call) is not dict
        or set(call) != {"name", "arguments"}
        or type(call["name"]) is not str
        or type(call["arguments"]) is not dict
        or call["name"] not in {"record_requirements", "discover_tools"}
        or body.candidate is not None
        or body.candidate_rejection is not None
    ):
        invalid()
    if len(sources.canonical(body.model_dump(mode="json")).encode()) > sources.MAX_BYTES:
        raise HTTPException(422, "Managed callback exceeds source budget")
    token = _token(request)
    try:
        async with asyncio.timeout(35):
            async with asyncio.timeout(5):
                await _identity(token, op)
            packet = tool_payload(body.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
            try:
                if len(request.headers.getlist(HEADER)) != 1:
                    raise ValueError("One proof required")
                verify_packet(request.headers.get(HEADER), packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
            except ContextProofUnavailable as exc:
                raise HTTPException(503, "Managed origin proof unavailable") from exc
            except ValueError as exc:
                raise HTTPException(403, "Managed origin proof invalid") from exc
            async with asyncio.timeout(5):
                initial = await _fresh(sid, tid, body, op)
            if call["name"] == "record_requirements":
                result = _record_envelope(body, initial)
            else:
                recorded = _record_envelope(body, initial, discovery=True)
                original = recorded["record"]["tool_field"]["request"]
                if original["mode"] != "selected" or call["arguments"] != {"query": " ".join(original["names"])}:
                    invalid()
                query = call["arguments"]["query"]
                if type(query) is not str or not 1 <= len(query) <= 1000:
                    invalid()
                result = await catalogs.tools(sid, context.scoped_request(request, {"query": query, "limit": 5}), query, 5, op)
                scope = initial["bundle"]["scope"]
                expected = {
                    "protocol": "builder-session-capabilities-v1",
                    "session_id": sid,
                    "tenant_id": op.tenant,
                    "user_id": op.user,
                    "agent_id": scope["agent_id"],
                    "version": scope["version"],
                    "category": "tools",
                }
                if (
                    type(result) is not dict
                    or any(result.get(key) != value for key, value in expected.items())
                    or result.get("selection_is_authorization") is not False
                ):
                    invalid()
                catalog = result.get("catalog")
                if (
                    type(catalog) is not dict
                    or catalog.get("tenant_id") != op.tenant
                    or catalog.get("subject") != "human:" + op.user
                    or catalog.get("agent_id") != scope["agent_id"]
                    or catalog.get("version") != scope["version"]
                    or catalog.get("config_digest") != scope["baseline_digest"]
                    or catalog.get("source") != "gateway_policy_search"
                ):
                    invalid()
            async with asyncio.timeout(5):
                await _identity(token, op)
            async with asyncio.timeout(5):
                current = await _fresh(sid, tid, body, op)
            if sources.canonical(initial) != sources.canonical(current):
                invalid()
            response = {
                "protocol": "managed-builder-tool-observation-v1",
                "session_id": sid,
                "turn_id": tid,
                "run_id": body.run_id,
                "tenant_id": op.tenant,
                "subject": "human:" + op.user,
                "definition_digest": body.definition_digest,
                "tool_name": call["name"],
                "result": result,
                "result_digest": payload_digest(result),
            }
            sources.canonical(response)
            return response
    except TimeoutError as exc:
        raise HTTPException(503, "Managed callback deadline exceeded; inspect original Run") from exc
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        raise HTTPException(409, "Managed multi-turn source invalid or changed") from exc


def reconstruct_record(bundle, arguments, plan_input):
    """Rebuild exact five-field native record from current original human rows."""
    expected = {"human_selection", "tools_source_selection", "selector_source_selection", "execution", "rag_generation"}
    if type(arguments) is not dict or set(arguments) != expected:
        raise sources.SourceError("V24 requires the exact source/selector five-field record")
    human = _resolve_human(bundle, arguments["human_selection"])
    tools = _resolve_tools(bundle, arguments["tools_source_selection"])
    selector_sources = selectors.resolve_sources(bundle, arguments["selector_source_selection"])
    mode, generation = arguments["execution"], arguments["rag_generation"]
    original_mode = human["fields"]["execution"]
    allowed_modes = (
        {original_mode}
        if original_mode is not None
        else {"selector"}
        if selector_sources["values"]
        else {"chat", "standalone", "rag", "keep"}
    )
    if type(mode) is not str or mode not in allowed_modes or mode == "keep" and plan_input.get("baseline") is None:
        raise sources.SourceError("Execution differs from original human source/selector")
    if (
        (mode == "rag") != (generation is not None)
        or generation is not None
        and (type(generation) is not str or generation not in {"keyword", "legacy", "structured_v2", "structured_v3", "structured_14b_v4"})
    ):
        raise sources.SourceError("Execution/generation pair differs")
    base = {
        "protocol": "builder-human-tools-composer-v2",
        "binding": _bind_plan_input(bundle, plan_input),
        "human_selection": deepcopy(arguments["human_selection"]),
        "tools_source_selection": deepcopy(arguments["tools_source_selection"]),
        "human_fields": human,
        "tool_field": tools,
        "postprocessing_repair": False,
        "executes_actions": False,
        "selection_is_authorization": False,
    }
    record = {**base, "requirements_digest": sources.digest(base)}
    value = {
        "protocol": NATIVE_PROTOCOL,
        "record": record,
        "execution": mode,
        "rag_generation": generation,
        "selector_source_selection": deepcopy(arguments["selector_source_selection"]),
        "selector_sources": selector_sources,
    }
    return {**value, "requirements_digest": sources.digest(value)}


_require = candidate_base._require
_equal = candidate_base._equal
_merge = candidate_base._merge
_scope = candidate_base._scope
_tools_current_equal = candidate_base._tools_current_equal
DEFAULT = candidate_base.DEFAULT
PROOF_KEYS = candidate_base.PROOF_KEYS
PROTOCOL = candidate_base.PROTOCOL


def _validate_compiled_candidate(
    bundle, plan_input, envelope, selection, candidate, *, current_execution=None, current_tools=None, current_models=None
):
    """Return verified full4 without changing it. Never accept a repair candidate.

    current_execution: private current {selection,execution,profile,observation}
    from actual model/RAG factory. current_tools: normalized private intersection
    from tools_from_current_catalog. Neither is read from envelope/proof.
    """
    _require(
        type(envelope) is dict
        and set(envelope) == {"protocol", "record_arguments", "record_result", "observations", "stage_evidence"}
        and envelope["protocol"] == PROTOCOL
    )
    record = reconstruct_record(bundle, envelope["record_arguments"], plan_input)
    _require(_equal(record, envelope["record_result"]))
    _require(
        type(selection) is dict
        and set(selection) == {"requirements_digest", "execution_selection", "tool_selection"}
        and selection["requirements_digest"] == record["requirements_digest"]
    )
    mode, generation = record["execution"], record["rag_generation"]
    if mode == "selector":
        choice = selection["execution_selection"]
        mode = "standalone" if choice == "standalone.local_generation" else "keep" if choice == "keep_current" else "chat"
        _require(choice in {"standalone.local_generation", "keep_current", "chat.default"})
    choice = {"chat": "chat.default", "keep": "keep_current", "standalone": "standalone.local_generation"}.get(mode)
    if mode == "rag":
        choice = "rag.keyword" if generation == "keyword" else "rag.neural_generation." + generation
    _require(selection["execution_selection"] == choice)
    observations = envelope["observations"]
    _require(type(observations) is list and 2 <= len(observations) <= 5)
    names, normalized = [], []
    expected_results = {"read_current_draft": {"baseline": plan_input.get("baseline")}, "record_requirements": record}
    request = record["record"]["tool_field"]["request"]
    required = ["read_current_draft", "record_requirements"]
    resource_name = "discover_models" if record["execution"] in {"selector", "standalone"} else "discover_rag" if mode == "rag" else None
    if resource_name:
        if record["execution"] == "selector" and mode in {"chat", "keep"}:
            _require(type(current_models) is dict)
            resource_observation = current_models
        else:
            _require(
                type(current_execution) is dict
                and set(current_execution) == {"selection", "execution", "profile", "observation"}
                and current_execution["selection"] == choice
            )
            resource_observation = current_execution["observation"]
        required.append(resource_name)
        expected_results[resource_name] = resource_observation
    if request["mode"] == "selected":
        if current_tools is None:
            raise HTTPException(503, "Current tool profile unavailable")
        required.append("discover_tools")
        expected_results["discover_tools"] = current_tools
    for item in observations:
        _require(type(item) is dict and set(item) == {"tool_name", "result"})
        name = item["tool_name"]
        _require(type(name) is str and name in required and name not in names)
        _require(
            _tools_current_equal(item["result"], expected_results[name])
            if name == "discover_tools"
            else _equal(item["result"], expected_results[name])
        )
        names.append(name)
        normalized.append({"tool_name": name, "result": record["record"] if name == "record_requirements" else item["result"]})
    _require(names[:2] == required[:2] and set(names) == set(required))
    observed_tools = next((v["result"] for v in observations if v["tool_name"] == "discover_tools"), None)
    baseline = plan_input.get("baseline")
    draft = deepcopy(DEFAULT if baseline is None else baseline)
    _require(type(draft) is dict and set(draft) == set(DEFAULT) and type(draft["config"]) is dict)
    fields = record["record"]["human_fields"]["fields"]
    config = fields["config_merge"] or {}
    _require(type(config) is dict)
    if fields["persona"] is not None:
        draft["system_prompt"] = fields["persona"]
    native = {
        "decision": "propose",
        "execution": {"selection": choice},
        "persona": {"kind": "keep"} if fields["persona"] is None else {"kind": "set", "value": fields["persona"]},
        "harness": {"kind": "keep"},
        "config": {"kind": "merge", "value": config} if config else {"kind": "keep"},
        "question": None,
    }
    if mode == "chat":
        _require(
            draft["harness"] in {None, "mock"}
            and not ({"synthetic_rag", "local_generation", "draft_tools", "draft_lifecycle", "quality_governed"} & set(draft["config"]))
        )
        execution = {"kind": "alias", "model_alias": "default-chat"}
        draft["model_alias"] = "default-chat"
    elif mode == "keep":
        _require(baseline is not None)
        execution = {"kind": "keep"}
    else:
        profile, execution = current_execution["profile"], current_execution["execution"]
        _require(type(profile) is dict and type(profile.get("config")) is dict)
        _require(type(execution) is dict and execution.get("kind") == ("verified_model" if mode == "standalone" else "verified_rag"))
        _require(
            draft["harness"] in {None, "mock"}
            and draft["config"].get("data_class", "public") == "public"
            and draft["config"].get("tools", []) == []
            and request["mode"] in {"keep", "none"}
        )
        protected = {
            "local_generation",
            "synthetic_rag",
            "draft_tools",
            "quality_tools",
            "draft_lifecycle",
            "quality_governed",
            "rag",
            "retrieval_config",
            "knowledge",
            "retrieval",
        }
        owned_key = "local_generation" if mode == "standalone" else "synthetic_rag"
        for key in protected & set(draft["config"]):
            _require(key == owned_key and _equal(draft["config"][key], profile["config"].get(key)))
        _require(not (set(config) & set(profile["config"])))
        draft.update(model_alias=profile["model_alias"], harness=profile["harness"])
        draft["config"].update(deepcopy(profile["config"]))
    lowered = {**deepcopy(native), "execution": deepcopy(execution)}
    declaration = deepcopy(lowered)
    draft["config"] = _merge(draft["config"], config)
    selected = selection["tool_selection"]
    _require(type(selected) is dict and selected.get("mode") == request["mode"])
    resolved = {"mode": request["mode"]}
    if request["mode"] != "keep":
        _require(not ({"tools", "quality_tools"} & set(config)))
    if request["mode"] == "selected":
        _require(set(selected) == {"mode", "profile_ref", "references"} and current_tools["quality_profile_available"] is True)
        _require(_equal(current_tools["scope"], _scope(bundle)) and selected["profile_ref"] == current_tools["profile_ref"])
        matches = [next((v for v in current_tools["items"] if v["name"] == name), None) for name in request["names"]]
        _require(all(v is not None for v in matches) and selected["references"] == [v["reference"] for v in matches])
        resolved.update(
            names=request["names"],
            profile_ref=selected["profile_ref"],
            references=selected["references"],
            observation_digest=observed_tools["observation_digest"],
        )
        _require(
            mode in {"chat", "keep"}
            and draft["harness"] in {None, "mock"}
            and draft["config"].get("data_class", "public") == "public"
            and not (
                {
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
                }
                & set(draft["config"])
            )
        )
        _require("quality_tools" not in draft["config"] or _equal(draft["config"]["quality_tools"], {"policy": "local-readonly-tools-v1"}))
        draft["config"].update(tools=deepcopy(request["names"]), quality_tools={"policy": "local-readonly-tools-v1"})
    else:
        _require(set(selected) == {"mode"})
        if request["mode"] in {"none", "inherit"} and mode in {"chat", "keep"}:
            _require("quality_tools" not in draft["config"])
            if request["mode"] == "none":
                draft["config"]["tools"] = []
            else:
                _require(not ({"local_generation", "synthetic_rag"} & set(draft["config"])))
                draft["config"].pop("tools", None)
    if mode in {"chat", "keep"} and request["mode"] != "keep":
        declaration["config"] = {"kind": "replace", "value": deepcopy(draft["config"])}
    # No opaque source object may introduce an unobserved model/tool capability.
    if mode in {"chat", "keep"}:
        for key in ("local_generation", "synthetic_rag"):
            _require(_equal(draft["config"].get(key), (baseline or DEFAULT)["config"].get(key)))
    if request["mode"] == "keep":
        for key in ("tools", "quality_tools"):
            _require(
                (key in draft["config"]) == (key in (baseline or DEFAULT)["config"])
                and _equal(draft["config"].get(key), (baseline or DEFAULT)["config"].get(key))
            )
    _require(type(candidate) is dict and _equal(candidate, draft))
    DraftPayload.model_validate(candidate)
    proof = envelope["stage_evidence"]
    _require(type(proof) is dict and set(proof) == PROOF_KEYS)
    for key, value in {
        "protocol": "builder-human-tools-composer-v2",
        "compiler_version": "builder-staged-intent-v4",
        "requirements": record["record"],
        "resolved_tool_operation": resolved,
        "typed_declaration": declaration,
        "compiled_intent": declaration,
        "input_digest": sources.digest(plan_input),
        "full_observations_digest": sources.digest(normalized),
        "candidate_digest": sources.digest(draft),
        "postprocessing_repair": False,
        "executes_actions": False,
        "confirmable": False,
        "selection_is_authorization": False,
    }.items():
        _require(_equal(proof[key], value))
    lowering = proof["execution_lowering"]
    _require(
        type(lowering) is dict
        and set(lowering)
        == {
            "native_intent",
            "lowered_intent",
            "execution_choice_version",
            "execution_choice_contract_digest",
            "execution_choice_digest",
            "lowering_policy",
            "postprocessing_repair",
        }
    )
    _require(
        _equal(lowering["native_intent"], native)
        and _equal(lowering["lowered_intent"], lowered)
        and lowering["lowering_policy"] == "explicit-observed-selection-v1"
        and lowering["postprocessing_repair"] is False
        and lowering["execution_choice_version"] == "builder-observed-execution-choices-v4"
        and lowering["execution_choice_contract_digest"] == "caac7646a310cf9fe884e175521eef13d10be7dfe9a8fd5a3acbdf6d7707601b"
    )
    _require(
        all(
            type(lowering[k]) is str and re.fullmatch("[a-f0-9]{64}", lowering[k])
            for k in ("execution_choice_contract_digest", "execution_choice_digest")
        )
    )
    return deepcopy(draft)


def _compatible_template(baseline, profile, *, rag=False):
    config = baseline["config"]
    if config.get("data_class", "public") != "public" or not _equal(config.get("tools", []), []):
        return False
    forbidden = {"draft_tools", "draft_lifecycle", "quality_governed", "rag", "retrieval_config", "knowledge", "retrieval"}
    forbidden.add("local_generation" if rag else "synthetic_rag")
    if not rag:
        forbidden.add("quality_tools")
    if forbidden & set(config) or any(
        config.get(k) for k in ("skills", "resource_mounts", "hooks", "model_versions", "user_input", "discovery", "summaries")
    ):
        return False
    if rag and (baseline["model_alias"] != "default-chat" or baseline["harness"] not in {None, "mock"}):
        return False
    owned = "synthetic_rag" if rag else "local_generation"
    return owned not in config or _equal(config[owned], profile["config"].get(owned))


def _selector_catalog(bundle, plan_input, record, observations, *, current_execution=None, current_models=None):
    """Independently derive descriptors from private fresh providers, never proof."""
    normalized = []
    for row in observations:
        _require(type(row) is dict and set(row) == {"tool_name", "result"})
        name, result = row["tool_name"], row["result"]
        if name == "record_requirements":
            continue
        if name == "discover_tools":
            normalized.append(
                {
                    "tool_name": name,
                    "result": {
                        "status": "verified_matches" if result["items"] else "no_match",
                        "items": [{"id": v["spec"]["capability_id"], "name": v["name"]} for v in result["items"]],
                    },
                }
            )
        elif name in {"read_current_draft", "discover_models", "discover_rag"}:
            normalized.append(deepcopy(row))
        else:
            raise sources.SourceError("Unexpected actual source observation")
    baseline = plan_input.get("baseline")
    fallback = baseline or DEFAULT
    config = fallback["config"]
    descriptors = []
    if not ({"synthetic_rag", "local_generation", "draft_tools", "draft_lifecycle", "quality_governed"} & set(config)) and fallback[
        "harness"
    ] in {None, "mock"}:
        descriptors.append(dict(selection="chat.default", model_alias="default-chat", harness=fallback["harness"], profile_kind="chat"))
    if baseline is not None:
        descriptors.append(
            dict(selection="keep_current", model_alias=baseline["model_alias"], harness=baseline["harness"], profile_kind="keep")
        )
    mode, generation = record["execution"], record["rag_generation"]
    actual_execution = current_execution
    if current_models is not None and current_models.get("status") == "verified_matches" and current_models.get("items"):
        actual_execution = candidate_base.execution_from_current_catalog({**record, "execution": "standalone"}, current_models)
    if actual_execution is not None:
        profile = actual_execution["profile"]
        rag = actual_execution["execution"]["kind"] == "verified_rag"
        if _compatible_template(fallback, profile, rag=rag):
            descriptors.append(
                dict(
                    selection=actual_execution["selection"],
                    model_alias=profile["model_alias"],
                    harness=profile["harness"],
                    profile_kind="rag" if rag else "standalone",
                    profile_id=profile["profile_id"],
                )
            )
    expected = {"chat": "chat.default", "keep": "keep_current", "standalone": "standalone.local_generation"}.get(mode)
    if mode == "rag":
        expected = "rag.keyword" if generation == "keyword" else "rag.neural_generation." + generation
    original_mode = record["record"]["human_fields"]["fields"]["execution"]
    tool_mode = record["record"]["tool_field"]["request"]["mode"]
    filtered = []
    for item in descriptors:
        if expected is not None and item["selection"] != expected:
            continue
        if item["profile_kind"] == "rag" and original_mode != "rag" and mode == "selector":
            continue
        if item["profile_kind"] in {"standalone", "rag"} and tool_mode in {"selected", "inherit"}:
            continue
        if (
            not record["selector_sources"]["values"]
            and baseline is not None
            and original_mode not in {"standalone", "rag"}
            and item["model_alias"] != baseline["model_alias"]
        ):
            continue
        filtered.append(item)
    return selectors.choices_catalog(bundle, record["selector_source_selection"], filtered, sources.digest(normalized), baseline)


def validate_candidate(
    bundle, plan_input, envelope, selection, candidate, *, current_execution=None, current_tools=None, current_models=None
):
    """Full independent v8 record, current selector, full4 and proof validation."""
    _require(
        type(envelope) is dict
        and set(envelope) == {"protocol", "record_arguments", "record_result", "observations", "stage_evidence"}
        and envelope["protocol"] == candidate_base.PROTOCOL
    )
    record = reconstruct_record(bundle, envelope["record_arguments"], plan_input)
    _require(_equal(record, envelope["record_result"]))
    _require(
        type(selection) is dict
        and set(selection) == {"requirements_digest", "selector_choice_ref", "tool_selection"}
        and selection["requirements_digest"] == record["requirements_digest"]
    )
    catalog = _selector_catalog(
        bundle, plan_input, record, envelope["observations"], current_execution=current_execution, current_models=current_models
    )
    reference = selection["selector_choice_ref"]
    if record["selector_sources"]["values"]:
        lowering = selectors.lower_selection(bundle, record["selector_source_selection"], catalog, reference)
    else:
        matches = [item for item in catalog["items"] if item["choice_ref"] == reference]
        _require(type(reference) is str and len(matches) == 1)
        lowering = {
            "protocol": "builder-observed-choice-without-selector-v1",
            "selector_requested": False,
            "execution_selection": matches[0]["selection"],
            "descriptor": deepcopy(matches[0]),
            "catalog_digest": catalog["catalog_digest"],
            "selector_choice_ref": reference,
            "postprocessing_repair": False,
            "selection_is_authorization": False,
        }
        lowering["lowering_digest"] = sources.digest(lowering)
    proof = envelope["stage_evidence"]
    _require(
        type(proof) is dict
        and set(proof) == PROOF_KEYS | {"selector_lowering", "raw_native_selection"}
        and _equal(proof["selector_lowering"], lowering)
        and _equal(proof["raw_native_selection"], selection)
    )
    projected = {**envelope, "stage_evidence": {k: deepcopy(v) for k, v in proof.items() if k in PROOF_KEYS}}
    private_selection = {
        "requirements_digest": record["requirements_digest"],
        "execution_selection": lowering["execution_selection"],
        "tool_selection": deepcopy(selection["tool_selection"]),
    }
    if record["execution"] == "selector" and lowering["execution_selection"] == "standalone.local_generation":
        current_execution = candidate_base.execution_from_current_catalog({**record, "execution": "standalone"}, current_models)
    return _validate_compiled_candidate(
        bundle,
        plan_input,
        projected,
        private_selection,
        candidate,
        current_execution=current_execution,
        current_tools=current_tools,
        current_models=current_models,
    )


async def current_resources(initial, request, op, record):
    """Fixed current providers; selector-only still performs real model discovery."""
    provider_record = record if record["execution"] != "selector" else {**record, "execution": "chat"}
    value = await candidate_base.current_resources(initial, request, op, provider_record)
    models = None
    if record["execution"] == "selector":
        scope = initial["bundle"]["scope"]
        raw = await candidate_base.builder_model_profiles.profiles(scope["session_id"], context.scoped_request(request, {}), op)
        models = context.project_models(raw, scope["session_id"], op, scope["agent_id"], scope["version"])
        _require(
            type(models) is dict
            and models.get("status") in {"verified_matches", "no_match", "unavailable"}
            and type(models.get("items")) is list
        )
    return {**value, "current_models": models}


def resources_equal(first, second):
    return candidate_base._resources_equal(first, second) and _equal(first["current_models"], second["current_models"])


async def execute_resource_callback(sid, tid, body, request, op):
    """Original signed calls only; source checks apply equally to all three tools."""
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if request.query_params or re.fullmatch(r"[a-f0-9]{32}", tid) is None:
        raise HTTPException(400, "Managed scope overrides are not accepted")
    call = body.tool_call
    _require(
        type(call) is dict
        and set(call) == {"name", "arguments"}
        and type(call["name"]) is str
        and call["name"] in {"read_current_draft", "discover_models", "discover_rag"}
        and type(call["arguments"]) is dict
        and body.candidate is None
        and body.candidate_rejection is None
    )
    if len(sources.canonical(body.model_dump(mode="json")).encode()) > sources.MAX_BYTES:
        raise HTTPException(422, "Managed callback exceeds source budget")
    name, args = call["name"], call["arguments"]
    token = _token(request)
    packet = tool_payload(body.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
    try:
        async with asyncio.timeout(35):
            await _identity(token, op)
            try:
                if len(request.headers.getlist(HEADER)) != 1:
                    raise ValueError("One origin proof required")
                verify_packet(request.headers.get(HEADER), packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
            except ContextProofUnavailable as exc:
                raise HTTPException(503, "Managed origin proof unavailable") from exc
            except ValueError as exc:
                raise HTTPException(403, "Managed origin proof invalid") from exc
            initial = await _fresh(sid, tid, body, op)
            scope = initial["bundle"]["scope"]
            if name == "read_current_draft":
                _require(args == {} and body.compilation_evidence is None)
                result = {"baseline": deepcopy(initial["planner_input"]["baseline"])}
            else:
                record = _record_envelope(body, initial, discovery=True)
                if name == "discover_models":
                    _require(args == {} and record["execution"] in {"standalone", "selector"} and record["rag_generation"] is None)
                    value = await builder_model_profiles.profiles(sid, context.scoped_request(request, {}), op)
                    result = context.project_models(value, sid, op, scope["agent_id"], scope["version"])
                else:
                    generation = record["rag_generation"]
                    _require(record["execution"] == "rag" and generation is not None)
                    strategy = "legacy" if generation == "keyword" else generation
                    expected = {"query": initial["planner_input"]["message"], "generation": strategy}
                    _require(sources.canonical(args) == sources.canonical(expected))
                    try:
                        value = await builder_rag_candidates_v3.build_candidates(
                            sid, context.scoped_request(request, {}), op, generation=strategy, query=args["query"]
                        )
                    except HTTPException as exc:
                        if exc.status_code != 409 or exc.detail != {"code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS"}:
                            raise
                        result = builder_rag_discovery_v3.wrap_observation(
                            {
                                "protocol": "managed-builder-rag-selection-required-v1",
                                "status": "selection_required",
                                "items": [],
                                "complete": False,
                                "selection_is_authorization": False,
                                "reason_code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS",
                            },
                            generation=strategy,
                        )
                    else:
                        result = builder_rag_candidates_v3.planning_observation(
                            value, sid=sid, agent=scope["agent_id"], version=scope["version"], op=op, generation=strategy
                        )
            await _identity(token, op)
            current = await _fresh(sid, tid, body, op)
            if sources.canonical(initial) != sources.canonical(current):
                invalid()
    except sources.SourceError as exc:
        raise HTTPException(409, "Managed resource source changed or is invalid") from exc
    except TimeoutError as exc:
        raise HTTPException(503, "Managed resource verification deadline exceeded") from exc
    return {
        "protocol": "managed-builder-tool-observation-v1",
        "session_id": sid,
        "turn_id": tid,
        "run_id": body.run_id,
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "definition_digest": body.definition_digest,
        "tool_name": name,
        "result": result,
        "result_digest": sources.digest(result),
    }


async def authorize_callback(sid, tid, body, request, op):
    """Fresh whole-ledger authorization; no tool, save or state transition."""
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if request.query_params or re.fullmatch(r"[a-f0-9]{32}", tid) is None:
        raise HTTPException(400, "Managed scope overrides are not accepted")
    token = _token(request)
    packet = {
        "protocol": "managed-builder-authorization-v1",
        "session_id": sid,
        "turn_id": tid,
        "operator_role": op.role.name,
        "body": body.model_dump(mode="json"),
    }
    try:
        async with asyncio.timeout(15):
            await _identity(token, op)
            try:
                if len(request.headers.getlist(HEADER)) != 1:
                    raise ValueError("One origin proof required")
                verify_packet(request.headers.get(HEADER), packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
            except ContextProofUnavailable as exc:
                raise HTTPException(503, "Managed origin proof unavailable") from exc
            except ValueError as exc:
                raise HTTPException(403, "Managed origin proof invalid") from exc
            initial = await _fresh(sid, tid, body, op)
            await _identity(token, op)
            current = await _fresh(sid, tid, body, op)
            if not _equal(initial, current):
                invalid()
    except TimeoutError as exc:
        raise HTTPException(503, "Managed authorization deadline exceeded") from exc
    return {
        "protocol": "managed-builder-authorization-result-v1",
        "run_id": body.run_id,
        "session_id": sid,
        "turn_id": tid,
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "definition_digest": body.definition_digest,
        "authorized": True,
        "source_digest": sources.digest(initial),
    }


async def execute_candidate_callback(sid, tid, body, request, op):
    """Signed read-only propose callback. Parent retains final baseline/CAS gates.

    All providers are fixed production functions, not a native/body override.
    Missing readiness/current permission is an HTTP failure, never rejection
    downgraded to a candidate. Runtime separately checks actual RunEvent proof.
    """
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if request.query_params or re.fullmatch(r"[a-f0-9]{32}", tid) is None:
        raise HTTPException(400, "Managed scope overrides are not accepted")
    call = body.tool_call
    _require(
        type(call) is dict
        and set(call) == {"name", "arguments"}
        and call["name"] == "propose_selection"
        and type(call["arguments"]) is dict
        and set(call["arguments"]) == {"selection"}
        and body.candidate is not None
        and body.candidate_rejection is None
    )
    if len(sources.canonical(body.model_dump(mode="json")).encode()) > sources.MAX_BYTES:
        raise HTTPException(422, "Managed callback exceeds source budget")
    token = _token(request)
    packet = tool_payload(body.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
    try:
        async with asyncio.timeout(90):
            await _identity(token, op)
            try:
                if len(request.headers.getlist(HEADER)) != 1:
                    raise ValueError("One origin proof required")
                verify_packet(request.headers.get(HEADER), packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
            except ContextProofUnavailable as exc:
                raise HTTPException(503, "Managed origin proof unavailable") from exc
            except ValueError as exc:
                raise HTTPException(403, "Managed origin proof invalid") from exc
            initial = await _fresh(sid, tid, body, op)
            env = body.compilation_evidence
            _require(type(env) is dict and "record_arguments" in env)
            recorded = reconstruct_record(initial["bundle"], env["record_arguments"], initial["planner_input"])
            resources = await current_resources(initial, request, op, recorded)
            value = body.candidate.model_dump(mode="json") if hasattr(body.candidate, "model_dump") else body.candidate
            verified = validate_candidate(
                initial["bundle"], initial["planner_input"], env, call["arguments"]["selection"], value, **resources
            )
            await _identity(token, op)
            current = await _fresh(sid, tid, body, op)
            if not _equal(initial, current):
                invalid()
            # Re-read current policy/catalog, not a first-read authorization cache.
            fresh_resources = await current_resources(current, request, op, recorded)
            if not resources_equal(resources, fresh_resources):
                invalid()
            await _identity(token, op)
            if not _equal(current, await _fresh(sid, tid, body, op)):
                invalid()
            # Parent integration: persist only the independently verified original
            # proof; final proposal and draft saves remain explicit human actions.
            async with db.SessionLocal() as audit_session:
                original_turn = await audit_session.get(db.BuilderConversationTurn, tid)
                await attach_original_witness(
                    audit_session,
                    original_turn,
                    initial=initial,
                    envelope=env,
                    selection=call["arguments"]["selection"],
                    candidate=verified,
                    resources=fresh_resources,
                    op=op,
                )
                await audit_session.commit()
    except sources.SourceError as exc:
        raise HTTPException(409, "Managed candidate source changed or is invalid") from exc
    except TimeoutError as exc:
        raise HTTPException(503, "Managed candidate verification deadline exceeded") from exc
    result = {"candidate": verified, "candidate_digest": sources.digest(verified), "confirmable": False, "executes_actions": False}
    return {
        "protocol": "managed-builder-tool-observation-v1",
        "session_id": sid,
        "turn_id": tid,
        "run_id": body.run_id,
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "definition_digest": body.definition_digest,
        "tool_name": "propose_selection",
        "result": result,
        "result_digest": sources.digest(result),
    }


async def execute_callback(sid, tid, body, request, op):
    """Versioned parent route dispatcher; never falls back to legacy callbacks."""
    call = body.tool_call
    if type(call) is not dict or type(call.get("name")) is not str:
        invalid()
    name = call["name"]
    if name in {"record_requirements", "discover_tools"}:
        return await execute_tool_callback(sid, tid, body, request, op)
    if name in {"read_current_draft", "discover_models", "discover_rag"}:
        return await execute_resource_callback(sid, tid, body, request, op)
    if name == "propose_selection":
        return await execute_candidate_callback(sid, tid, body, request, op)
    invalid()


WITNESS_PROTOCOL = "builder-human-selector-tools-proposal-witness-v2"
WITNESS_KEYS = {
    "protocol",
    "scope",
    "turn_id",
    "managed_run",
    "source_bundle",
    "planner_input",
    "compilation_evidence",
    "selection",
    "candidate",
    "candidate_digest",
    "executes_actions",
    "confirmable",
    "witness_digest",
}


def _checked_witness(value):
    """V24-only witness shape, original scope and static version proof."""
    _require(type(value) is dict and set(value) == WITNESS_KEYS and len(sources.canonical(value).encode()) <= sources.MAX_BYTES * 3)
    core = {k: v for k, v in value.items() if k != "witness_digest"}
    _require(
        value["protocol"] == WITNESS_PROTOCOL
        and value["executes_actions"] is False
        and value["confirmable"] is False
        and value["witness_digest"] == sources.digest(core)
        and value["candidate_digest"] == sources.digest(value["candidate"])
    )
    bundle, binding, plan = value["source_bundle"], value["managed_run"], value["planner_input"]
    sources.source_catalog(bundle)
    _require(
        _equal(value["scope"], bundle["scope"])
        and value["turn_id"] == bundle["current_turn_id"]
        and type(binding) is dict
        and client.bound_profile(binding) == (_ACTIVE_VERSION.get().profile, _ACTIVE_VERSION.get().policy)
        and binding.get("source_bundle_digest") == bundle["bundle_digest"]
        and binding.get("planner_input_digest") == sources.digest(plan)
        and type(binding.get("session_revision")) is int
        and binding["session_revision"] == bundle["scope"]["session_revision"]
    )
    _require(client.bound_resource(binding) is not None and client.bound_native(binding) is not None)
    _bind_plan_input(bundle, plan)
    return value


def checked_witness(value):
    """Parent-facing finalize/save hook fails closed with the original safe 409."""
    try:
        return _checked_witness(value)
    except (sources.SourceError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise HTTPException(409, "Original managed selector proposal source cannot be proved; nothing saved") from exc


def make_witness(initial, envelope, selection, candidate, *, current_execution=None, current_tools=None, current_models=None):
    verified = validate_candidate(
        initial["bundle"],
        initial["planner_input"],
        envelope,
        selection,
        candidate,
        current_execution=current_execution,
        current_tools=current_tools,
        current_models=current_models,
    )
    value = {
        "protocol": WITNESS_PROTOCOL,
        "scope": deepcopy(initial["bundle"]["scope"]),
        "turn_id": initial["bundle"]["current_turn_id"],
        "managed_run": deepcopy(initial["binding"]),
        "source_bundle": deepcopy(initial["bundle"]),
        "planner_input": deepcopy(initial["planner_input"]),
        "compilation_evidence": deepcopy(envelope),
        "selection": deepcopy(selection),
        "candidate": verified,
        "candidate_digest": sources.digest(verified),
        "executes_actions": False,
        "confirmable": False,
    }
    return checked_witness({**value, "witness_digest": sources.digest(value)})


def bind_action_payload(payload, witness):
    from console_api.builder_contracts import BuilderToolCall

    checked_witness(witness)
    _require(type(payload) is dict)
    call = BuilderToolCall.model_validate(payload.get("call"))
    scope = witness["scope"]
    _require(
        payload.get("tenant_id") == scope["tenant_id"]
        and payload.get("user_id") == scope["user_id"]
        and call.action.value == "save_draft"
        and call.agent_id == scope["agent_id"]
        and call.version == scope["version"]
        and call.request_id == "conversation-" + witness["turn_id"]
        and type(call.expected_revision) is int
        and call.expected_revision == scope["agent_revision"]
        and _equal(call.arguments, witness["candidate"])
        and sources.digest(payload.get("baseline")) == witness["managed_run"].get("baseline_digest")
    )
    if "managed_proposal" in payload:
        _require(_equal(payload["managed_proposal"], witness))
    return {**deepcopy(payload), "managed_proposal": deepcopy(witness)}


async def attach_original_witness(session, turn, *, initial, envelope, selection, candidate, resources, op):
    """Explicit audit write into the original planning Turn; never an action/save.

    Fresh complete rows, target, assignment and typed JSON remain in the one SQL
    predicate. The caller owns commit; subsequent finalize and human-save CAS are
    separate gates. No original source, input_digest or RunEvent is rewritten.
    """
    from sqlalchemy import and_, exists, func, select, update

    from console_api import builder_multiturn_confirm_v1 as confirmation
    from console_api import builder_sessions as sessions

    _require(op.role >= Role.ADMIN and isinstance(turn, db.BuilderConversationTurn))
    bundle, scope = initial["bundle"], initial["bundle"]["scope"]
    sid, tid = scope["session_id"], bundle["current_turn_id"]
    _require((turn.id, turn.session_id, turn.tenant_id, turn.user_id) == (tid, sid, op.tenant, op.user))
    await session.refresh(turn)
    target = await sessions.owned_session(session, sid, op)
    rows = list(
        (
            await session.scalars(
                select(db.BuilderConversationTurn)
                .where(db.BuilderConversationTurn.session_id == sid)
                .order_by(db.BuilderConversationTurn.created_at, db.BuilderConversationTurn.id)
                .limit(sources.MAX_TURNS + 1)
                .execution_options(populate_existing=True)
            )
        ).all()
    )
    baseline = await sessions.target_baseline(session, op, target.agent_id, target.version)
    _require(
        _equal(reader.build_source_bundle(target, turn, rows, baseline), bundle)
        and turn.state == "planning"
        and turn.result is None
        and type(turn.input) is dict
        and _equal(turn.input.get("managed_run"), initial["binding"])
        and _equal(turn.input.get("planner_input"), initial["planner_input"])
    )
    witness = make_witness(initial, envelope, selection, candidate, **resources)
    original = deepcopy(turn.input)
    if "managed_proposal_witness" in original:
        _require(_equal(original["managed_proposal_witness"], witness))
        return deepcopy(witness)
    target_query = select(db.AgentVersion.id).where(
        db.AgentVersion.tenant_id == op.tenant, db.AgentVersion.agent_id == scope["agent_id"], db.AgentVersion.version == scope["version"]
    )
    if baseline is None:
        baseline_condition = ~exists(target_query)
    else:
        baseline_condition = exists(
            target_query.where(
                db.AgentVersion.revision == baseline["revision"],
                db.AgentVersion.status == baseline["status"],
                *[
                    confirmation._json_condition(db.AgentVersion.config, baseline[key])
                    if key == "config"
                    else getattr(db.AgentVersion, key).is_(None)
                    if baseline[key] is None
                    else getattr(db.AgentVersion, key) == baseline[key]
                    for key in DEFAULT
                ],
            )
        )
    actor_condition = True
    if op.role == Role.ADMIN:
        actor_condition = ~exists(
            select(db.Agent.id).where(db.Agent.tenant_id == op.tenant, db.Agent.agent_id == scope["agent_id"])
        ) | exists(
            select(db.UserAgent.id).where(
                db.UserAgent.tenant_id == op.tenant, db.UserAgent.user == op.user, db.UserAgent.agent_id == scope["agent_id"]
            )
        )
    history = [
        exists(
            select(db.BuilderConversationTurn.id)
            .where(
                db.BuilderConversationTurn.id == row.id,
                db.BuilderConversationTurn.session_id == sid,
                db.BuilderConversationTurn.tenant_id == op.tenant,
                db.BuilderConversationTurn.user_id == op.user,
                confirmation._json_condition(db.BuilderConversationTurn.input, deepcopy(row.input)),
                db.BuilderConversationTurn.input_digest == row.input_digest,
                db.BuilderConversationTurn.state == row.state,
                confirmation._json_condition(db.BuilderConversationTurn.result, deepcopy(row.result)),
                db.BuilderConversationTurn.created_at == row.created_at,
            )
            .correlate(None)
        )
        for row in rows
    ]
    count = (
        select(func.count())
        .select_from(db.BuilderConversationTurn)
        .where(db.BuilderConversationTurn.session_id == sid)
        .correlate(None)
        .scalar_subquery()
    )
    session_condition = exists(
        select(db.BuilderSession.id).where(
            db.BuilderSession.id == sid,
            db.BuilderSession.tenant_id == op.tenant,
            db.BuilderSession.user_id == op.user,
            db.BuilderSession.agent_id == scope["agent_id"],
            db.BuilderSession.version == scope["version"],
            db.BuilderSession.revision == scope["session_revision"],
            db.BuilderSession.pending_action_id.is_(None),
        )
    )
    changed = await session.execute(
        update(db.BuilderConversationTurn)
        .where(
            db.BuilderConversationTurn.id == tid,
            db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant,
            db.BuilderConversationTurn.user_id == op.user,
            confirmation._json_condition(db.BuilderConversationTurn.input, original),
            db.BuilderConversationTurn.input_digest == turn.input_digest,
            db.BuilderConversationTurn.state == "planning",
            confirmation._json_condition(db.BuilderConversationTurn.result, None),
            and_(session_condition, baseline_condition, actor_condition, count == len(rows), *history),
        )
        .values(input={**original, "managed_proposal_witness": witness})
        .execution_options(synchronize_session=False)
    )
    _require(changed.rowcount == 1)
    return deepcopy(witness)


_resources_equal = resources_equal


async def requires_guard(session, sid, aid, op):
    import sys

    from console_api import builder_multiturn_confirm_v1 as common

    return await common.requires_guard(session, sid, aid, op, version_service=sys.modules[__name__])


async def validate_confirmation(sid, aid, request, op):
    import sys

    from console_api import builder_multiturn_confirm_v1 as common

    return await common.validate_confirmation(sid, aid, request, op, version_service=sys.modules[__name__])


def cas_predicate(guard, *, after_claim=False):
    from console_api import builder_multiturn_confirm_v1 as common

    return common.cas_predicate(guard, after_claim=after_claim)
