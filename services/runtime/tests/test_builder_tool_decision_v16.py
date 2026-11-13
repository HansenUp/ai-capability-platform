"""Explicit strategy discovery: synthetic observations only, zero native."""

import json
from copy import deepcopy

import pytest
from test_builder_tool_decision_v13 import rag_observation, read, request
from test_builder_tool_decision_v14 import native

from runtime.execution import builder_rag_candidates as rag
from runtime.execution import builder_tool_decision_v15 as old
from runtime.execution import builder_tool_decision_v16 as v


def observed(strategy="legacy"):
    context = rag_observation()["result"]
    if strategy in ("structured_v2", "structured_v3"):
        item = context["items"][1]
        item["profile"]["profile_id"] = (
            "local-neural-generation-json-v2" if strategy == "structured_v2" else "local-neural-generation-json-v3"
        )
        item["profile"]["config"]["synthetic_rag"]["generation"]["policy"] = (
            v.STRUCTURED_GENERATION_POLICY if strategy == "structured_v2" else v.CITED_GENERATION_POLICY
        )
        item["profile_ref"] = rag.profile_ref(item["profile"])
        context["context_digest"] = v.digest({k: x for k, x in context.items() if k != "context_digest"})
    return {"tool_name": "discover_rag", "result": {"protocol": v.RAG_DISCOVERY_PROTOCOL, "generation": strategy, "context": context}}


def built(obs):
    return v.build_input(request(), obs, step=len(obs), remaining_tokens=20000, remaining_seconds=900, remaining_native_calls=8)


@pytest.mark.parametrize(
    "args",
    [
        {"query": "x"},
        {"query": "x", "generation": None},
        {"query": "x", "generation": "default"},
        {"query": " ", "generation": "legacy"},
        {"query": "x", "generation": "legacy", "actor": "override"},
    ],
)
def test_discovery_requires_explicit_bounded_strategy(args):
    with pytest.raises(ValueError):
        v.check_call({"name": "discover_rag", "arguments": args})


@pytest.mark.parametrize("strategy", ["legacy", "structured_v2", "structured_v3"])
def test_actual_policy_choices_compile_exactly_and_native_remains_raw(strategy):
    obs = [read(), observed(strategy)]
    selection = "rag.neural_generation." + strategy
    table = v.execution_choice_table(request(), obs)
    assert [x["selection"] for x in table["items"]] == ["chat.default", "rag.keyword", selection]
    raw = native(selection)
    before = deepcopy(raw)
    plan, evidence = v.compile_observed_intent(raw, request(), obs)
    assert raw == before == evidence["native_intent"]
    assert plan.draft.config == obs[1]["result"]["context"]["items"][1]["profile"]["config"]
    assert evidence["lowered_intent"]["execution"]["kind"] == "verified_rag"
    assert evidence["postprocessing_repair"] is False
    view = v.prompt_view(built(obs))
    assert selection in json.dumps(view)
    assert obs[1]["result"]["context"]["items"][1]["profile_ref"] not in json.dumps(view)
    assert built(obs).observations[1].result == obs[1]["result"]


def test_latest_strategy_replaces_old_and_unavailable_does_not_restore_old():
    obs = [read(), observed(), observed("structured_v2")]
    assert "rag.neural_generation.legacy" not in [x["selection"] for x in v.execution_choice_table(request(), obs)["items"]]
    with pytest.raises(ValueError):
        v.lower_native_intent(native("rag.neural_generation.legacy"), request(), obs)
    last = observed("structured_v2")
    context = last["result"]["context"]
    context.update(status="unavailable", items=[])
    context["context_digest"] = v.digest({k: x for k, x in context.items() if k != "context_digest"})
    assert [x["selection"] for x in v.execution_choice_table(request(), obs + [last])["items"]] == ["chat.default"]


@pytest.mark.parametrize("mutation", ["mismatch", "extra", "null", "unknown"])
def test_untrusted_shape_or_actual_policy_mismatch_fails_closed(mutation):
    value = observed()
    if mutation == "mismatch":
        value["result"]["generation"] = "structured_v2"
    elif mutation == "extra":
        value["result"]["actor"] = "fake"
    else:
        ctx = value["result"]["context"]
        item = ctx["items"][1]
        item["profile"]["config"]["synthetic_rag"]["generation"]["policy"] = None if mutation == "null" else "unknown"
        item["profile_ref"] = rag.profile_ref(item["profile"])
        ctx["context_digest"] = v.digest({k: x for k, x in ctx.items() if k != "context_digest"})
    with pytest.raises(ValueError):
        v.observed_body(request(), [read(), value])


def test_versioned_raw_schema_and_legacy_unchanged():
    definitions = v.raw_tool_definitions()
    spec = next(x for x in definitions if x["name"] == "discover_rag")
    assert set(spec["input_schema"]["required"]) == {"query", "generation"}
    assert (
        old.check_call({"name": "discover_rag", "arguments": {"query": "x", "generation": "structured_v2"}})["arguments"]["generation"]
        == "structured_v2"
    )
    with pytest.raises(ValueError):
        old.check_call({"name": "discover_rag", "arguments": {"query": "x", "generation": "structured_v3"}})
    assert v.TOOL_CATALOG_VERSION == "builder-managed-tool-catalog-v4"
    assert v.CHOICE_CONTRACT_VERSION == "builder-observed-execution-choices-v3"
    schema = v.decision_schema(built([read()]))
    assert "generation" in schema["$defs"]["Rag"]["properties"]["arguments"]["required"]


def test_ambiguity_is_controlled_observation_without_any_profile():
    from test_builder_tool_decision_v11 import clarification, directory

    result = {
        "protocol": v.RAG_DISCOVERY_PROTOCOL,
        "generation": "structured_v2",
        "context": directory("discover_rag", "selection_required")["result"],
    }
    obs = [read(), {"tool_name": "discover_rag", "result": result}]
    assert [x["selection"] for x in v.execution_choice_table(request(), obs)["items"]] == ["chat.default"]
    assert v.parse_decision(json.dumps(clarification("OBSERVED_RAG_SELECTION_REQUIRED")), built(obs))["decision"] == "clarify"
    result["context"]["unexpected"] = True
    with pytest.raises(ValueError):
        v.observed_body(request(), obs)


def test_native_decision_discovery_retains_original_strategy_arguments():
    for strategy in ["legacy", "structured_v2", "structured_v3"]:
        value = {
            "decision": "tool_call",
            "call": {"name": "discover_rag", "arguments": {"query": "Literal original demand.", "generation": strategy}},
            "question": None,
            "reason_code": None,
            "candidate_digest": None,
        }
        assert v.parse_decision(json.dumps(value), built([read()])) == value


def test_v3_is_not_defaulted_and_latest_v3_replaces_v2_without_mixing_profiles():
    history = [read(), observed("structured_v2"), observed("structured_v3")]
    before = deepcopy(history)
    choices = v.execution_choice_table(request(), history)["items"]
    assert [x["selection"] for x in choices] == ["chat.default", "rag.keyword", "rag.neural_generation.structured_v3"]
    assert history == before and built(history).observations[-2].result["generation"] == "structured_v2"
    with pytest.raises(ValueError):
        v.lower_native_intent(native("rag.neural_generation.structured_v2"), request(), history)
    context = history[-1]["result"]["context"]
    context.update(status="unavailable", items=[])
    context["context_digest"] = v.digest({k: value for k, value in context.items() if k != "context_digest"})
    assert [x["selection"] for x in v.execution_choice_table(request(), history)["items"]] == ["chat.default"]


@pytest.mark.parametrize(
    "id,policy",
    [
        ("local-neural-generation-json-v2", "bounded-cited-chat-json-v3"),
        ("local-neural-generation-json-v3", "bounded-cited-chat-json-v2"),
        ("local-neural-generation-json-v3", None),
    ],
)
def test_v3_actual_id_policy_cross_pairs_rejected(id, policy):
    value = observed("structured_v3")
    context = value["result"]["context"]
    item = context["items"][1]
    item["profile"]["profile_id"] = id
    item["profile"]["config"]["synthetic_rag"]["generation"]["policy"] = policy
    item["profile_ref"] = rag.profile_ref(item["profile"])
    context["context_digest"] = v.digest({k: x for k, x in context.items() if k != "context_digest"})
    with pytest.raises(ValueError):
        v.observed_body(request(), [read(), value])
