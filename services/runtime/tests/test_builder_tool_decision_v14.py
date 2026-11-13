"""V14 raw readable selections and budget; no native or caller authority."""

import json
from copy import deepcopy

import pytest
from test_builder_declarative_v6_integration import intent
from test_builder_tool_decision_v13 import candidate, draft, finish, rag_observation, read, request

from runtime.execution import builder_managed_loop as contract
from runtime.execution import builder_tool_decision_v14 as v


def body(obs, original=None, remaining=8):
    return v.build_input(
        original or request(), obs, step=len(obs), remaining_tokens=20000, remaining_seconds=900, remaining_native_calls=remaining
    )


def native(selection="chat.default"):
    value = intent()
    value["execution"] = {"selection": selection}
    return value


def call(selection="chat.default"):
    return {
        "decision": "tool_call",
        "call": {"name": "propose_intent", "arguments": {"intent": native(selection)}},
        "question": None,
        "reason_code": None,
        "candidate_digest": None,
    }


def test_readable_choices_require_actual_read_and_keep_requires_original_baseline():
    assert v.execution_choice_table(request(), [])["items"] == []
    assert [x["selection"] for x in v.execution_choice_table(request(), [read()])["items"]] == ["chat.default"]
    baseline = draft("original")
    assert "keep_current" in [x["selection"] for x in v.execution_choice_table(request(baseline), [read(baseline)])["items"]]
    with pytest.raises(v.DecisionError):
        v.lower_native_intent(native("keep_current"), request(), [read()])
    with pytest.raises(ValueError):
        v.build_input(request(), [], step=0, remaining_tokens=1000, remaining_seconds=900, remaining_native_calls=True)


def test_raw_selection_stays_raw_and_exact_sealed_mapping_is_separately_evidenced():
    obs = [read(), rag_observation()]
    raw = native("rag.neural_generation")
    before = deepcopy(raw)
    plan, evidence = v.compile_observed_intent(raw, request(), obs)
    assert raw == before and evidence["native_intent"] == raw and evidence["model_intent"] == raw
    assert evidence["lowered_intent"]["execution"] == {"kind": "verified_rag", "profile_ref": obs[1]["result"]["items"][1]["profile_ref"]}
    assert plan.draft.config["synthetic_rag"]["generation"]["model_digest"] == "e" * 64
    assert v.check_call(call("rag.neural_generation")["call"]) == call("rag.neural_generation")["call"]
    assert evidence["postprocessing_repair"] is False
    assert evidence["execution_choice_contract_digest"] == v.choice_contract_digest()
    assert evidence["execution_choice_digest"] == v.execution_choice_table(request(), obs)["choice_digest"]


def test_unknown_or_legacy_selection_never_defaults_repairs_or_compiles():
    for selection in ["rag.neural_generation", "rag.unknown", "standalone.local_generation"]:
        with pytest.raises(v.DecisionError):
            v.lower_native_intent(native(selection), request(), [read()])
    legacy = intent()
    with pytest.raises(ValueError):
        v.check_call({"name": "propose_intent", "arguments": {"intent": legacy}})
    with pytest.raises(v.DecisionError):
        v.parse_decision(json.dumps(call("rag.unknown")), body([read()]))


def test_prompt_uses_actual_traits_and_hides_backend_profile_selectors():
    obs = [read(), rag_observation()]
    built = body(obs)
    before = built.model_dump(mode="json")
    view = v.prompt_view(built)
    text = json.dumps(view, ensure_ascii=False)
    for item in obs[1]["result"]["items"]:
        assert item["profile_ref"] not in text
    entries = {x["selection"]: x for x in view["execution_choices"]["items"]}
    assert entries["rag.neural_generation"]["traits"] == {"hybrid": True, "neural": True, "rerank": True, "local_generation": True}
    assert all("execution" not in x for x in entries.values())
    assert view["execution_choices"]["choice_digest"] == v.execution_choice_table(request(), obs)["choice_digest"]
    assert built.model_dump(mode="json") == before


def test_budget_reserves_proposal_finish_and_final_candidate_cannot_be_revised():
    observed = [read()]
    assert v.parse_decision(json.dumps(call()), body(observed, remaining=2))["call"]["name"] == "propose_intent"
    discover = {
        "decision": "tool_call",
        "call": {"name": "discover_models", "arguments": {}},
        "question": None,
        "reason_code": None,
        "candidate_digest": None,
    }
    with pytest.raises(v.DecisionError):
        v.parse_decision(json.dumps(discover), body(observed, remaining=2))
    current = draft("candidate")
    with_candidate = [read(), candidate(current)]
    assert v.parse_decision(json.dumps(finish(current)), body(with_candidate, remaining=1))["decision"] == "finish"
    with pytest.raises(v.DecisionError):
        v.parse_decision(json.dumps(call()), body(with_candidate, remaining=1))
    assert v.parse_decision(json.dumps(call()), body(with_candidate, remaining=2))["decision"] == "tool_call"
    with pytest.raises(v.DecisionError):
        v.decision_schema(body([], remaining=2))


def test_rejection_does_not_restore_older_candidate_and_raw_feedback_remains_readable():
    current = draft("old")
    rejected = {
        "tool_name": "propose_intent",
        "result": {
            "candidate_rejected": True,
            "candidate": None,
            "reason_code": v.CandidateRejected.code,
            "original_intent": native(),
            "confirmable": False,
            "executes_actions": False,
        },
    }
    built = body([read(), candidate(current), rejected])
    view = v.prompt_view(built)
    assert view["latest_candidate"] is None and view["tool_observations"][-1]["result"]["original_intent"] == native()
    with pytest.raises(v.DecisionError):
        v.parse_decision(json.dumps(finish(current)), built)


def test_raw_tool_schema_is_independent_and_choice_contract_is_static():
    original = deepcopy(contract.tool_definitions())
    raw = v.raw_tool_definitions()
    assert original == contract.tool_definitions() and raw != original
    assert len(raw) == 5 and v.MAX_NATIVE_CALLS == 8 and contract.MAX_NATIVE_CALLS == 6
    assert v.TOOL_CATALOG_VERSION == "builder-managed-tool-catalog-v2"
    assert v.tool_catalog()["tools"][4]["argument_keys"] == ["intent"]
    a = v.execution_choice_table(request(), [read()])
    b = v.execution_choice_table(request(), [read(), rag_observation()])
    assert a["contract_digest"] == b["contract_digest"] == v.choice_contract_digest() and a["choice_digest"] != b["choice_digest"]
    raw[-1]["input_schema"].clear()
    assert v.raw_tool_definitions()[-1]["input_schema"]


def test_standalone_observed_profile_maps_exactly_and_current_baseline_is_not_replaced():
    from test_builder_declarative_intent import body as observed_fixture

    models = observed_fixture().capabilities.models.model_dump(mode="json")
    obs = [read(), {"tool_name": "discover_models", "result": models}]
    plan, proof = v.compile_observed_intent(native("standalone.local_generation"), request(), obs)
    selected = models["items"][0]
    assert plan.draft.config["local_generation"] == selected["config"]["local_generation"]
    assert proof["lowered_intent"]["execution"] == {"kind": "verified_model", "profile_id": selected["profile_id"]}
    assert selected["profile_id"] not in json.dumps(v.prompt_view(body(obs)), ensure_ascii=False)
    baseline = draft("previous")
    kept, _ = v.compile_observed_intent(native("keep_current"), request(baseline), [read(baseline)])
    assert kept.draft.config == baseline["config"] and kept.draft.system_prompt == "literal"
    baseline["config"]["tools"] = ["already-authorized-tool"]
    with pytest.raises(v.CandidateRejected):
        v.compile_observed_intent(native("standalone.local_generation"), request(baseline), [read(baseline), obs[1]])
