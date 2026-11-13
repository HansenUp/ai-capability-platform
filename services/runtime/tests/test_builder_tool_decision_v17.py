"""Known generation facts clarify protocol; no intent inference or model call."""

import json
from copy import deepcopy

import pytest
from test_builder_tool_decision_v16 import native, observed, read, request

from runtime.execution import builder_tool_decision_v16 as previous
from runtime.execution import builder_tool_decision_v17 as v


def built(observations):
    return v.build_input(
        request(), observations, step=len(observations), remaining_tokens=20000, remaining_seconds=900, remaining_native_calls=8
    )


def test_unobserved_is_not_reported_as_unsupported_or_missing_policy():
    facts = v.observed_rag_generation_facts(built([read()]))
    assert facts["observation_state"] == "unobserved" and facts["status"] == "unobserved"
    assert facts["discovery_generation"] is None and facts["items"] == []


@pytest.mark.parametrize(
    "strategy,policy", [("legacy", None), ("structured_v2", "bounded-cited-chat-json-v2"), ("structured_v3", "bounded-cited-chat-json-v3")]
)
def test_known_facts_come_from_actual_profile_not_user_words(strategy, policy):
    obs = [read(), observed(strategy)]
    original = deepcopy(obs)
    body = built(obs)
    view = v.prompt_view(body)
    facts = view["observed_rag_generation_facts"]
    assert facts["discovery_generation"] == strategy
    assert facts["generation_strategy_is_target_config_key"] is False
    assert facts["compiler_fills_profile_fields"] is True
    assert facts["items"][0] == {
        "selection": "rag.keyword",
        "mode": "keyword",
        "generation_strategy": None,
        "target_generation_policy": None,
    }
    assert facts["items"][1] == {
        "selection": "rag.neural_generation." + strategy,
        "mode": "neural_generation",
        "generation_strategy": strategy,
        "target_generation_policy": policy,
    }
    assert obs == original
    body.plan_input.message = "Completely unrelated domain words do not alter observed facts."
    assert v.observed_rag_generation_facts(body) == facts


def test_explicit_selection_compiles_exact_profile_without_invented_policy_strategy_config():
    obs = [read(), observed("structured_v3")]
    raw = native("rag.neural_generation.structured_v3")
    plan, evidence = v.compile_observed_intent(raw, request(), obs)
    assert plan.draft.config == obs[-1]["result"]["context"]["items"][1]["profile"]["config"]
    assert "generation_strategy" not in plan.draft.config and "generation_policy" not in plan.draft.config
    assert evidence["native_intent"] == raw and evidence["postprocessing_repair"] is False


def test_latest_unavailable_removes_old_known_values_without_rewriting_history():
    old = observed("structured_v2")
    latest = observed("structured_v3")
    ctx = latest["result"]["context"]
    ctx.update(status="unavailable", items=[])
    ctx["context_digest"] = v.digest({k: x for k, x in ctx.items() if k != "context_digest"})
    body = built([read(), old, latest])
    facts = v.observed_rag_generation_facts(body)
    assert facts["discovery_generation"] == "structured_v3" and facts["status"] == "unavailable" and facts["items"] == []
    assert body.observations[-2].result == old["result"]


def test_schema_permissions_budget_and_lowering_contract_unchanged():
    obs = [read(), observed("structured_v3")]
    body = built(obs)
    old = previous.build_input(request(), obs, step=2, remaining_tokens=20000, remaining_seconds=900, remaining_native_calls=8)
    assert v.decision_schema(body) == previous.decision_schema(old)
    assert v.sampling_schema(body) == previous.sampling_schema(old)
    assert v.choice_contract_digest() == previous.choice_contract_digest()
    assert [x["input_schema"] for x in v.raw_tool_definitions()] == [x["input_schema"] for x in previous.raw_tool_definitions()]
    assert v.TOOL_CATALOG_VERSION == "builder-managed-tool-catalog-v5" and v.PROJECTION_VERSION == "builder-managed-tool-prompt-v8"
    assert v.MAX_NATIVE_CALLS == 8 and "保存" in v.SYSTEM
    text = json.dumps(v.prompt_view(body), ensure_ascii=False)
    assert obs[1]["result"]["context"]["items"][1]["profile_ref"] not in text
