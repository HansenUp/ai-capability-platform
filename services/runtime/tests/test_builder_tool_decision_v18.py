"""Explicit target14 discovery, synthetic trusted observations, no inference."""

from copy import deepcopy

import pytest
from test_builder_tool_decision_v16 import native, observed, read, request

from runtime.execution import builder_rag_candidates as rag
from runtime.execution import builder_tool_decision_v17 as old
from runtime.execution import builder_tool_decision_v18 as v


def target14():
    value = observed("structured_v3")
    value["result"]["generation"] = "structured_14b_v4"
    context = value["result"]["context"]
    item = context["items"][1]
    item["profile"]["profile_id"] = "local-neural-generation-14b-json-v4"
    item["profile"]["config"]["synthetic_rag"]["generation"]["policy"] = v.TARGET14_GENERATION_POLICY
    item["profile_ref"] = rag.profile_ref(item["profile"])
    context["context_digest"] = v.digest({k: x for k, x in context.items() if k != "context_digest"})
    return value


def build(obs):
    return v.build_input(request(), obs, step=len(obs), remaining_tokens=20000, remaining_seconds=900, remaining_native_calls=8)


def test_explicit_target14_choice_compiles_exact_observed_profile():
    obs = [read(), target14()]
    before = deepcopy(obs)
    raw = native("rag.neural_generation.structured_14b_v4")
    plan, evidence = v.compile_observed_intent(raw, request(), obs)
    assert plan.draft.config == obs[1]["result"]["context"]["items"][1]["profile"]["config"]
    assert evidence["native_intent"] == raw and evidence["postprocessing_repair"] is False
    facts = v.prompt_view(build(obs))["observed_rag_generation_facts"]["items"][1]
    assert facts["target_generation_policy"] == v.TARGET14_GENERATION_POLICY
    assert facts["target_model_family"] == "qwen2.5-14b" and facts["answer_max_chars"] == 100
    assert obs == before


@pytest.mark.parametrize("mutation", ["legacy_id", "requested_v3", "null", "unknown"])
def test_cross_pair_and_requested_generation_mismatch_rejected(mutation):
    value = target14()
    context = value["result"]["context"]
    item = context["items"][1]
    if mutation == "legacy_id":
        item["profile"]["profile_id"] = "local-neural-generation-json-v3"
    elif mutation == "requested_v3":
        value["result"]["generation"] = "structured_v3"
    else:
        item["profile"]["config"]["synthetic_rag"]["generation"]["policy"] = None if mutation == "null" else "unknown"
    item["profile_ref"] = rag.profile_ref(item["profile"])
    context["context_digest"] = v.digest({k: x for k, x in context.items() if k != "context_digest"})
    with pytest.raises(ValueError):
        v.observed_body(request(), [read(), value])


def test_no_implicit_upgrade_and_old_version_does_not_accept_new_selector():
    args = {"name": "discover_rag", "arguments": {"query": "unchanged original query", "generation": "structured_14b_v4"}}
    assert v.check_call(args) == args
    with pytest.raises(ValueError):
        old.check_call(args)
    with pytest.raises(ValueError):
        v.lower_native_intent(native("rag.neural_generation.structured_14b_v4"), request(), [read(), observed("structured_v3")])
    assert v.MAX_NATIVE_CALLS == old.MAX_NATIVE_CALLS == 8
    assert v.TOOL_CATALOG_VERSION == "builder-managed-tool-catalog-v6"
    assert v.CHOICE_CONTRACT_VERSION == "builder-observed-execution-choices-v4"
    assert v.tool_catalog_digest() != old.tool_catalog_digest()
    assert v.choice_contract_digest() != old.choice_contract_digest()
