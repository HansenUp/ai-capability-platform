"""V13 pure candidate review/revision and actual-profile traits, no native."""

import json
from copy import deepcopy

import pytest
from test_builder_declarative_v6_integration import intent
from test_builder_rag_patch_v5 import profile

from runtime.execution import builder_rag_candidates as rag
from runtime.execution import builder_tool_decision_v12 as previous
from runtime.execution import builder_tool_decision_v13 as decision


def request(baseline=None):
    return {"message": "Configure a generic agent.", "history": [], "baseline": baseline, "capabilities": None}


def read(baseline=None):
    return {"tool_name": "read_current_draft", "result": {"baseline": baseline}}


def body(observed, original=None):
    return decision.build_input(original or request(), observed, step=len(observed), remaining_tokens=20000, remaining_seconds=900)


def candidate(value):
    return {
        "tool_name": "propose_intent",
        "result": {"candidate": value, "candidate_digest": decision.digest(value), "confirmable": False, "executes_actions": False},
    }


def draft(persona):
    return {
        "system_prompt": persona,
        "model_alias": "default-chat",
        "harness": None,
        "config": {"opaque": {"constructor": "existing", "values": [None, False, 1]}},
    }


def rag_observation():
    keyword = profile()
    generated = deepcopy(keyword)
    generated.update(profile_id="local-neural-generation-v1", mode="neural_generation")
    generated["config"]["synthetic_rag"].update(
        search={
            "mode": "hybrid",
            "vector_index_digest": "b" * 64,
            "rerank": True,
            "neural": {"embedding_digest": "c" * 64, "reranker_digest": "d" * 64},
        },
        generation={"model_digest": "e" * 64, "evaluation": {"model_digest": "f" * 64, "policy_version": "cited-claims-nli-v1"}},
    )
    value = {
        "protocol": "builder-rag-planning-context-v1",
        "status": "verified_matches",
        "items": [{"profile_ref": rag.profile_ref(p), "profile": p} for p in [keyword, generated]],
        "complete": False,
        "selection_is_authorization": False,
    }
    value["context_digest"] = decision.digest(value)
    return {"tool_name": "discover_rag", "result": value}


def finish(value):
    return {"decision": "finish", "call": None, "question": None, "reason_code": None, "candidate_digest": decision.digest(value)}


def test_traits_are_from_verified_real_config_not_mode_or_filename_words():
    observed = [read(), rag_observation()]
    built = body(observed)
    full_before = built.model_dump(mode="json")
    view = decision.prompt_view(built)
    items = view["request"]["capabilities"]["rag_profiles"]["items"]
    assert items[0]["traits"] == {"hybrid": False, "neural": False, "rerank": False, "local_generation": False}
    assert items[1]["traits"] == {"hybrid": True, "neural": True, "rerank": True, "local_generation": True}
    misleading = deepcopy(observed[1]["result"]["items"][0]["profile"])
    misleading.update(mode="neural_generation", profile_id="misleading-neural-label")
    assert not any(decision._rag_profile_traits(misleading).values())
    assert built.model_dump(mode="json") == full_before
    assert view["request"]["capabilities"]["selection_is_authorization"] is False


def test_latest_candidate_shows_complete_four_fields_and_historical_digest_only():
    first, last = draft("first"), draft("last")
    built = body([read(), candidate(first), candidate(last)])
    frozen = built.model_dump(mode="json")
    view = decision.prompt_view(built)
    assert view["latest_candidate"] == {
        "draft": last,
        "candidate_digest": decision.digest(last),
        "confirmable": False,
        "executes_actions": False,
    }
    summaries = [item["result"] for item in view["tool_observations"] if item["tool_name"] == "propose_intent"]
    assert summaries[0]["historical"] is True and summaries[0]["candidate_available"] is False
    assert summaries[1]["historical"] is False and summaries[1]["candidate_available"] is True
    assert "draft" not in summaries[0]
    assert built.model_dump(mode="json") == frozen
    view["latest_candidate"]["draft"]["config"]["opaque"]["values"].append("view mutation")
    assert built.model_dump(mode="json") == frozen


def test_last_rejected_result_clears_candidate_without_fallback_or_contradictory_summary():
    old = draft("old")
    rejection = {
        "tool_name": "propose_intent",
        "result": {
            "candidate_rejected": True,
            "candidate": None,
            "reason_code": decision.CandidateRejected.code,
            "confirmable": False,
            "executes_actions": False,
        },
    }
    built = body([read(), candidate(old), rejection])
    view = decision.prompt_view(built)
    assert view["latest_candidate"] is None
    assert not any(row["result"].get("candidate_available") for row in view["tool_observations"])
    assert view["tool_observations"][-1]["result"]["candidate_rejected"] is True
    with pytest.raises(decision.DecisionError):
        decision.parse_decision(json.dumps(finish(old)), built)


def test_existing_candidate_allows_only_real_proposal_revision_finish_or_refuse():
    current = draft("current")
    built = body([read(), rag_observation(), candidate(current)])
    schema = decision.decision_schema(built)
    assert {b["properties"]["decision"]["const"] for b in schema["oneOf"]} == {"tool_call", "finish", "refuse"}
    tool_branch = next(b for b in schema["oneOf"] if b["properties"]["decision"]["const"] == "tool_call")
    assert tool_branch["properties"]["call"]["oneOf"] == [{"$ref": "#/$defs/Propose"}]
    native = {
        "decision": "tool_call",
        "call": {"name": "propose_intent", "arguments": {"intent": intent()}},
        "question": None,
        "reason_code": None,
        "candidate_digest": None,
    }
    assert decision.parse_decision(json.dumps(native), built) == native
    for name, args in [
        ("read_current_draft", {}),
        ("discover_models", {}),
        ("discover_tools", {"query": "generic"}),
        ("discover_rag", {"query": "generic"}),
    ]:
        value = deepcopy(native)
        value["call"] = {"name": name, "arguments": args}
        with pytest.raises(decision.DecisionError):
            decision.parse_decision(json.dumps(value), built)
    clarification = {
        "decision": "clarify",
        "call": None,
        "question": "Already specified target restriction?",
        "reason_code": "OBSERVED_RAG_OPTIONS_NEED_INPUT",
        "candidate_digest": None,
    }
    with pytest.raises(decision.DecisionError):
        decision.parse_decision(json.dumps(clarification), built)


def test_revision_compiles_against_original_baseline_not_previous_candidate():
    baseline = draft("original")
    original = request(baseline)
    first = intent()
    first["persona"] = {"kind": "set", "value": "first"}
    first["config"] = {"kind": "merge", "value": {"first_only": True}}
    first_plan, _ = decision.compile_observed_intent(first, original, [read(baseline)])
    first_draft = first_plan.draft.model_dump(mode="json")
    second = intent()
    second["persona"] = {"kind": "set", "value": "second"}
    second["config"] = {"kind": "keep"}
    observed = [read(baseline), candidate(first_draft)]
    revised, _ = decision.compile_observed_intent(second, original, observed)
    full = revised.draft.model_dump(mode="json")
    assert full["system_prompt"] == "second"
    assert full["config"] == baseline["config"] and "first_only" not in full["config"]
    newest = body([*observed, candidate(full)], original)
    assert decision.parse_decision(json.dumps(finish(full)), newest) == finish(full)
    with pytest.raises(decision.DecisionError):
        decision.parse_decision(json.dumps(finish(first_draft)), newest)


def test_plain_missing_input_clarification_gate_before_candidate_is_not_removed():
    built = body([read(), rag_observation()])
    value = {
        "decision": "clarify",
        "call": None,
        "question": "Which available source option?",
        "reason_code": "OBSERVED_RAG_OPTIONS_NEED_INPUT",
        "candidate_digest": None,
    }
    assert decision.parse_decision(json.dumps(value), built) == value
    assert decision.prompt_view(built)["latest_candidate"] is None


def test_guide_and_original_input_unchanged_projection_v4_distinguishes_target_scope():
    assert decision.TOOL_CATALOG_VERSION == previous.TOOL_CATALOG_VERSION
    assert decision.tool_catalog_digest() == previous.tool_catalog_digest()
    assert decision.contract.MAX_NATIVE_CALLS == 6 and decision.contract.MAX_STEPS == 8
    original = request()
    built = body([read()], original)
    view = decision.prompt_view(built)
    assert view["protocol"] == decision.PROJECTION_VERSION == "builder-managed-tool-prompt-v4"
    for key in ["message", "history", "baseline"]:
        assert view["request"][key] == original[key]
    assert built.plan_input.model_dump(mode="json") == original
    assert "目标禁用项" in decision.SYSTEM and "不保存、不执行" in decision.SYSTEM
    copied = deepcopy(view)
    assert copied.pop("projection_digest") == decision.digest(copied)
