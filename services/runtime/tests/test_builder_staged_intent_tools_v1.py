from copy import deepcopy

import pytest

from ai_contract import ToolSpec
from ai_contract import builder_human_sources_v1 as source
from runtime.execution import builder_multiturn_sources_v1 as fields
from runtime.execution import builder_multiturn_tool_sources_v1 as tool_fields
from runtime.execution import builder_staged_intent_tools_v1 as composer
from runtime.execution import builder_tool_intent_v1 as tools


def fixture(mode="none", baseline=None, extra=""):
    message = (
        '人设逐字为“公开合成助手”；执行模式为chat；保留config.x_flags={"enabled":false,"n":1,"ratio":1.0,"empty":null}；工具模式为 '
        + mode
        + extra
    )
    scope = {
        "tenant_id": "default",
        "user_id": "alice",
        "session_id": "a" * 64,
        "agent_id": "target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 0,
        "baseline_digest": source.digest(baseline),
    }
    turn = {
        "turn_id": "current",
        "request_id": "request",
        "tenant_id": "default",
        "user_id": "alice",
        "session_id": "a" * 64,
        "session_revision": 1,
        "state": "planning",
        "agent_id": "target",
        "version": "1",
        "turn_input_digest": "c" * 64,
        "message": message,
        "assistant_result": None,
    }
    bundle = source.build_bundle(scope, [turn], current_turn_id="current", pending_action_id=None)
    hc = fields.field_catalog(bundle)
    hs = {"protocol": fields.PROTOCOL, "bundle_digest": hc["bundle_digest"], "catalog_digest": hc["catalog_digest"]}
    for field, item in hc["fields"].items():
        hs[field + "_ref"] = item["items"][0]["field_ref"] if item["status"] == "unique" else None
    tc = tool_fields.tool_field_catalog(bundle)
    ts = {
        "protocol": tool_fields.PROTOCOL,
        "bundle_digest": tc["bundle_digest"],
        "catalog_digest": tc["catalog_digest"],
        "tools_ref": tc["items"][0]["field_ref"],
    }
    current = {
        "tenant_id": "default",
        "subject": "human:alice",
        "session_id": "a" * 64,
        "agent_id": "target",
        "version": "1",
        "session_revision": 1,
        "baseline_digest": source.digest(baseline),
    }
    return bundle, hs, ts, {"message": message, "history": [], "baseline": baseline, "capabilities": None}, current


def compile_case(parts, selection, observations=None):
    bundle, hs, ts, plan, scope = parts
    if observations is None:
        observations = [{"tool_name": "read_current_draft", "result": {"baseline": plan["baseline"]}}]
    if observations and observations[0]["tool_name"] == "read_current_draft":
        record = composer.record_requirements(bundle, hs, ts, plan)
        observations = [observations[0], {"tool_name": "record_requirements", "result": record}, *observations[1:]]
    return composer.compile_proposal(
        bundle,
        hs,
        ts,
        execution_selection="chat.default",
        tool_selection=selection,
        plan_input=plan,
        current_scope=scope,
        observations=observations or [{"tool_name": "read_current_draft", "result": {"baseline": plan["baseline"]}}],
    )


@pytest.mark.parametrize("mode", ["none", "inherit"])
def test_original_fields_typed_operation_before_single_compile(mode):
    parts = fixture(mode)
    plan, proof = compile_case(parts, {"mode": mode})
    assert plan.draft.system_prompt == "公开合成助手"
    cfg = plan.draft.config
    assert cfg["x_flags"] == {"enabled": False, "n": 1, "ratio": 1.0, "empty": None}
    assert type(cfg["x_flags"]["ratio"]) is float
    assert (cfg.get("tools") == []) if mode == "none" else "tools" not in cfg
    assert proof["typed_declaration"]["config"]["kind"] == "replace"
    assert proof["postprocessing_repair"] is False


def test_selected_current_descriptor_and_human_names_exact():
    parts = fixture("selected", extra=' ["ticket.search"]')
    scope = parts[-1]
    spec = ToolSpec(name="ticket.search", description="synthetic", capability_id="cap.ticket.search", data_class="public")
    obs = tools.observe_tools(scope, [spec], quality_profile_available=True)
    chosen = {"mode": "selected", "profile_ref": obs["profile_ref"], "references": [obs["items"][0]["reference"]]}
    observations = [{"tool_name": "read_current_draft", "result": {"baseline": None}}, {"tool_name": "discover_tools", "result": obs}]
    plan, proof = compile_case(parts, chosen, observations)
    assert plan.draft.config["tools"] == ["ticket.search"]
    assert plan.draft.config["quality_tools"] == {"policy": "local-readonly-tools-v1"}
    assert proof["requirements"]["tool_field"]["request"]["names"] == ["ticket.search"]
    with pytest.raises(tools.ToolClarification, match="DISCOVERY_REQUIRED"):
        compile_case(parts, chosen)


@pytest.mark.parametrize("failure", ["source_ref", "owner", "baseline", "read_missing"])
def test_current_source_and_authority_not_cached(failure):
    parts = fixture()
    if failure == "source_ref":
        parts[1]["persona_ref"] = "f" * 16
    elif failure == "owner":
        parts[-1]["subject"] = "human:bob"
    elif failure == "baseline":
        parts[3]["baseline"] = {"system_prompt": "changed", "model_alias": "default-chat", "harness": None, "config": {}}
    obs = [{"tool_name": "discover_models", "result": {"status": "no_match", "items": []}}] if failure == "read_missing" else None
    with pytest.raises(ValueError):
        compile_case(parts, {"mode": "none"}, obs)


def test_mode_cannot_silently_fallback_or_source_conflict():
    parts = fixture("none")
    with pytest.raises(ValueError):
        compile_case(parts, {"mode": "inherit"})
    changed = deepcopy(parts)
    # Changed original source cannot be injected through an already selected field.
    changed[0]["turns"][0]["message"] += "；工具模式为 inherit"
    with pytest.raises(ValueError):
        compile_case(changed, {"mode": "none"})


@pytest.mark.parametrize("failure", ["missing", "changed", "late"])
def test_actual_record_tool_result_is_mandatory(failure):
    bundle, hs, ts, plan, scope = fixture()
    read = {"tool_name": "read_current_draft", "result": {"baseline": None}}
    record = composer.record_requirements(bundle, hs, ts, plan)
    observations = [read]
    if failure == "changed":
        record["human_fields"]["fields"]["persona"] = "injected"
        observations.append({"tool_name": "record_requirements", "result": record})
    elif failure == "late":
        observations += [
            {"tool_name": "discover_models", "result": {"status": "no_match", "items": []}},
            {"tool_name": "record_requirements", "result": record},
        ]
    with pytest.raises(ValueError):
        composer.compile_proposal(
            bundle,
            hs,
            ts,
            execution_selection="chat.default",
            tool_selection={"mode": "none"},
            plan_input=plan,
            current_scope=scope,
            observations=observations,
        )
