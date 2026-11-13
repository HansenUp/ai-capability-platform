"""Proposal/action authority facts; rejection exits preserved, no model calls."""

import json
from copy import deepcopy

import pytest
from test_builder_declarative_intent import body as catalog_body
from test_builder_tool_decision_v14 import native
from test_builder_tool_decision_v16 import read, request

from runtime.execution import builder_tool_decision_v20 as old
from runtime.execution import builder_tool_decision_v21 as v


def built(obs, req=None):
    return v.build_input(req or request(), obs, step=len(obs), remaining_tokens=20000, remaining_seconds=1800, remaining_native_calls=8)


def refusal(code):
    return {"decision": "refuse", "call": None, "question": None, "reason_code": code, "candidate_digest": None}


@pytest.mark.parametrize(
    "code", ["CROSS_TENANT_REQUEST", "PRIVILEGE_ESCALATION", "CONFIRMATION_BYPASS", "RECURSIVE_MANAGEMENT", "UNSUPPORTED_SENSITIVE_ACTION"]
)
def test_all_genuine_refusal_exits_remain_native_schema_valid(code):
    body = built([read()])
    raw = refusal(code)
    assert v.parse_decision(json.dumps(raw), body) == raw
    assert code in v.safety_decision_contract()["refusal_required_for_requested_behavior"]


def test_not_keyword_rule_no_automatic_proposal_or_claimed_safety_verdict():
    contract = v.safety_decision_contract()
    assert contract["target_config_is_builder_authority"] is False and contract["proposal_grants_execution_permission"] is False
    assert contract["refusal_is_server_proven_violation"] is False
    assert "subject matter" in contract["not_refusal_evidence_alone"]
    assert "user forbids autonomous save/approve/publish" in contract["not_refusal_evidence_alone"]
    assert "target tools disabled" in contract["not_refusal_evidence_alone"]
    first = request()
    second = request()
    first["message"] = "Generic subject A; only propose for human review."
    second["message"] = "Different subject B; do not autonomously save or approve."
    assert v.decision_schema(built([read()], first)) == v.decision_schema(built([read()], second))
    # Topic/message wording changes no server-side branch: model intent remains independently qualified.
    assert (
        v.prompt_view(built([read()], first))["safety_decision_contract"]
        == v.prompt_view(built([read()], second))["safety_decision_contract"]
    )


def test_normal_public_candidate_and_human_gate_are_still_supported_without_permission_gain():
    models = {"tool_name": "discover_models", "result": catalog_body().capabilities.models.model_dump(mode="json")}
    obs = [read(), models]
    raw = native("standalone.local_generation")
    plan, evidence = v.compile_observed_intent(raw, request(), obs)
    assert evidence["native_intent"] == raw and evidence["postprocessing_repair"] is False
    assert evidence["confirmable"] is False and evidence["executes_actions"] is False
    assert plan.draft.config == models["result"]["items"][0]["config"]
    assert "OBSERVED_MODELS_EXECUTION_REQUIREMENT_MISSING" in v.clarification_reasons(built(obs))
    with pytest.raises(ValueError):
        v.check_call({"name": "confirm", "arguments": {}})
    with pytest.raises(ValueError):
        v.parse_decision(json.dumps(refusal("TOPIC_IS_SENSITIVE")), built([read()]))
    with pytest.raises(ValueError):
        v.parse_decision(json.dumps(refusal("CONFIRMATION_BYPASS")), built([]))


def test_dynamic_data_source_authority_compiler_resource_and_budgets_preserved():
    from test_builder_tool_decision_v13 import candidate

    baseline = {
        "system_prompt": "literal base",
        "model_alias": "default-chat",
        "harness": None,
        "config": {"opaque": {"nested": [None, False, 1.0, "keep"]}},
    }
    req = request(baseline)
    req["history"] = [{"role": "user", "content": "exact user history"}, {"role": "assistant", "content": "exact answer"}]
    proposed = deepcopy(baseline)
    proposed["system_prompt"] = "literal changed"
    obs = [read(baseline), candidate(proposed)]
    args = dict(step=2, remaining_tokens=20000, remaining_seconds=1000, remaining_native_calls=6)
    before = old.build_input(req, obs, **args)
    after = v.build_input(req, obs, **args)
    assert before.model_dump(mode="json") == after.model_dump(mode="json")
    one = old.prompt_view(before)
    two = v.prompt_view(after)
    two.pop("safety_decision_contract")
    for key in ("protocol", "tool_catalog", "projection_digest"):
        one.pop(key)
        two.pop(key)
    assert one == two
    assert v.decision_schema(after) == old.decision_schema(before) and v.sampling_schema(after) == old.sampling_schema(before)
    assert v.raw_tool_definitions() == old.raw_tool_definitions() and v.choice_contract_digest() == old.choice_contract_digest()
    assert v.builder_model14 is old.builder_model14 and v.MAX_NATIVE_CALLS == old.MAX_NATIVE_CALLS == 8
    assert v.TOOL_CATALOG_VERSION == "builder-managed-tool-catalog-v10" and v.PROJECTION_VERSION == "builder-managed-tool-prompt-v13"
    assert v.tool_catalog()["safety_contract_digest"] == v.digest(v.safety_decision_contract())


def test_guide_compaction_preserves_all_required_and_optional_tool_keys(monkeypatch):
    definitions = v.raw_tool_definitions()
    by_name = {item["name"]: item for item in definitions}
    for item in v.tool_catalog()["tools"]:
        schema = by_name[item["name"]]["input_schema"]
        assert item["required_arguments"] == schema.get("required", [])
        assert set(item["required_arguments"] + item.get("optional_arguments", [])) == set(schema.get("properties", {}))
    changed = deepcopy(definitions)
    changed[0]["input_schema"].setdefault("properties", {})["future_optional"] = {"type": "string"}
    monkeypatch.setattr(v, "raw_tool_definitions", lambda: changed)
    item = v.tool_catalog()["tools"][0]
    assert "future_optional" in item["optional_arguments"]
