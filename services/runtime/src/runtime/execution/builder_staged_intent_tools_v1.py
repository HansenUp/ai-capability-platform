"""Human-source and current-tool composition before a single guarded compile.

Unregistered. No transport, persistence, model execution, ACL cache or output repair.
The caller supplies fresh owned bundles and actual paired Broker observations.
"""

from __future__ import annotations

import hashlib
from copy import deepcopy
from pathlib import Path

from ai_contract import builder_human_sources_v1 as sources
from runtime.execution import builder_declarative_intent as declarative
from runtime.execution import builder_multiturn_sources_v1 as human
from runtime.execution import builder_multiturn_tool_sources_v1 as tool_sources
from runtime.execution import builder_planner as planner
from runtime.execution import builder_tool_decision_v18 as execution
from runtime.execution import builder_tool_intent_v1 as tools

PROTOCOL = "builder-human-tools-composer-v1"
COMPILER_VERSION = "builder-staged-intent-v4"
QUALIFICATION = "NOT_QUALIFIED"


def contract_digest():
    return sources.digest(
        {
            "protocol": PROTOCOL,
            "human": human.contract_digest(),
            "tool_sources": tool_sources.contract_digest(),
            "tools": tools.contract_digest(),
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        }
    )


def record_requirements(bundle, human_selection, tool_source_selection, plan_input):
    binding = human.bind_plan_input(bundle, plan_input)
    fields = human.resolve_selection(bundle, human_selection)
    tool_field = tool_sources.resolve_tool_field(bundle, tool_source_selection)
    result = {
        "protocol": PROTOCOL,
        "binding": binding,
        "human_selection": deepcopy(human_selection),
        "tools_source_selection": deepcopy(tool_source_selection),
        "human_fields": fields,
        "tool_field": tool_field,
        "postprocessing_repair": False,
        "executes_actions": False,
        "selection_is_authorization": False,
    }
    return {**result, "requirements_digest": sources.digest(result)}


def _observed(plan_input, observations, scope, expected_record):
    raw = plan_input.model_dump(mode="json") if hasattr(plan_input, "model_dump") else plan_input
    normalized, actual_tools, read, recorded = [], None, False, False
    for item in observations:
        item = item.model_dump(mode="json") if hasattr(item, "model_dump") else item
        if type(item) is not dict or set(item) != {"tool_name", "result"}:
            raise sources.SourceError("Exact paired observation required")
        name, result = item["tool_name"], item["result"]
        if name == "read_current_draft":
            if read or result != {"baseline": raw.get("baseline")}:
                raise sources.SourceError("Actual original baseline read required")
            read = True
        elif not read:
            raise sources.SourceError("Current read must precede resource observation")
        if name == "record_requirements":
            if recorded or sources.canonical(result) != sources.canonical(expected_record):
                raise sources.SourceError("Actual human requirements record differs")
            recorded = True
            continue
        if name != "read_current_draft" and not recorded:
            raise sources.SourceError("Actual record must precede discovery")
        if name == "discover_tools":
            actual_tools = tools.validate_observation(result, expected_scope=scope)
            normalized.append(
                {
                    "tool_name": name,
                    "result": {
                        "status": "verified_matches" if actual_tools["items"] else "no_match",
                        "items": [{"id": v["spec"]["capability_id"], "name": v["name"]} for v in actual_tools["items"]],
                    },
                }
            )
        elif name in {"read_current_draft", "discover_models", "discover_rag"}:
            normalized.append(deepcopy(item))
        else:
            raise sources.SourceError("Unexpected resource observation")
    if not read or not recorded:
        raise sources.SourceError("Actual owned read and requirements record required")
    return execution.observed_body(plan_input, normalized), normalized, actual_tools


def _merge(base, update):
    result = deepcopy(base)
    for key, value in update.items():
        result[key] = _merge(result[key], value) if type(value) is dict and type(result.get(key)) is dict else deepcopy(value)
    return result


def compile_proposal(
    bundle, human_selection, tool_source_selection, *, execution_selection, tool_selection, plan_input, observations, current_scope
):
    """Resolve references and declared operations, then compile exactly once.

    This never accepts a previously generated candidate to mutate. The native
    caller chooses refs; source values and config ops are deterministic lowering.
    """
    record = record_requirements(bundle, human_selection, tool_source_selection, plan_input)
    scope = tools.Scope.model_validate(current_scope).model_dump()
    owned = bundle["scope"]
    expected = {
        "tenant_id": owned["tenant_id"],
        "subject": "human:" + owned["user_id"],
        "session_id": owned["session_id"],
        "agent_id": owned["agent_id"],
        "version": owned["version"],
        "session_revision": owned["session_revision"],
        "baseline_digest": owned["baseline_digest"],
    }
    if scope != expected:
        raise tools.ToolAuthorityChanged()
    body, normalized, observed_tools = _observed(plan_input, observations, scope, record)
    fields = record["human_fields"]["fields"]
    mode = fields["execution"]
    expected_choice = {"chat": "chat.default", "keep": "keep_current", "standalone": "standalone.local_generation"}.get(mode)
    if expected_choice is not None and execution_selection != expected_choice:
        raise sources.SourceError("Execution differs from original human declaration")
    if mode == "rag" and not execution_selection.startswith("rag."):
        raise sources.SourceError("RAG declaration requires a real observed RAG selection")
    if mode is None and execution_selection == "keep_current" and body.baseline is None:
        raise sources.SourceError("No baseline execution to preserve")
    request = record["tool_field"]["request"]
    # Opaque source config owns its literal keys; do not silently override an
    # overlapping explicit tool declaration, even if values happen to match.
    config = fields["config_merge"]
    if request["mode"] != "keep" and config and ({"tools", "quality_tools"} & set(config)):
        raise tools.ToolClarification("BUILDER_TOOLS_SOURCE_CONFIG_CONFLICT")
    persona = fields["persona"]
    native = {
        "decision": "propose",
        "execution": {"selection": execution_selection},
        "persona": {"kind": "keep"} if persona is None else {"kind": "set", "value": persona},
        "harness": {"kind": "keep"},
        "config": {"kind": "keep"} if not config else {"kind": "merge", "value": config},
        "question": None,
    }
    parsed, lowering = execution.lower_native_intent(native, plan_input, normalized)
    declaration = parsed.model_dump(mode="json")
    template = declaration["execution"]["kind"] in {"verified_model", "verified_rag"}
    kind = "rag" if execution_selection.startswith("rag.") else "standalone" if template else "chat"
    old = body.baseline.config if body.baseline else planner.builder_patch.DEFAULT_DRAFT["config"]
    merged = _merge(old, config or {})
    resolved = tools.resolve_selection(request, tool_selection, observation=observed_tools, expected_scope=scope)
    if template:
        if request["mode"] not in {"keep", "none"}:
            raise tools.ToolClarification("BUILDER_TOOLS_EXECUTION_INCOMPATIBLE")
        # Verified templates already atomically own tools=[]; this is a guard,
        # not a second tools write that conflicts with that sealed template.
        table = execution.execution_choice_table(plan_input, normalized)
        matches = [v for v in table["items"] if v["selection"] == execution_selection]
        if len(matches) != 1 or not matches[0].get("can_apply", True):
            raise tools.ToolClarification("BUILDER_TOOLS_EXECUTION_INCOMPATIBLE")
    elif request["mode"] != "keep":
        harness = body.baseline.harness if body.baseline else None
        composed = tools.apply_configuration(
            merged, request, tool_selection, observation=observed_tools, expected_scope=scope, execution_kind=kind, harness=harness
        )
        declaration["config"] = {"kind": "replace", "value": composed}
    plan, compiled = declarative.compile_intent(declarative.Intent.model_validate(declaration), body)
    if template and request["mode"] == "none" and plan.draft.config.get("tools") != []:
        raise tools.ToolClarification("BUILDER_TOOLS_TEMPLATE_NOT_EMPTY")
    proof = {
        "protocol": PROTOCOL,
        "compiler_version": COMPILER_VERSION,
        "requirements": record,
        "resolved_tool_operation": resolved,
        "typed_declaration": declaration,
        "compiled_intent": compiled,
        "execution_lowering": lowering,
        "input_digest": sources.digest(plan_input.model_dump(mode="json") if hasattr(plan_input, "model_dump") else plan_input),
        "full_observations_digest": sources.digest(observations),
        "candidate_digest": sources.digest(plan.draft.model_dump(mode="json")),
        "postprocessing_repair": False,
        "executes_actions": False,
        "confirmable": False,
        "selection_is_authorization": False,
    }
    return plan, proof
