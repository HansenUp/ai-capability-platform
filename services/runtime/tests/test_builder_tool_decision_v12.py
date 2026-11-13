"""V12 actual tool-purpose prompt guide contracts; substituted engines only."""

import hashlib
import json
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.execution import builder_model14
from runtime.execution import builder_tool_decision_v11 as previous
from runtime.execution import builder_tool_decision_v12 as decision


def request():
    return {"message": "Configure a generic helper.", "history": [], "baseline": None, "capabilities": None}


def observations():
    return [
        {"tool_name": "read_current_draft", "result": {"baseline": None}},
        {"tool_name": "discover_models", "result": {"status": "no_verified_matches", "items": []}},
    ]


def built(module=decision, observed=None, original=None):
    observed = observations() if observed is None else observed
    return module.build_input(original or request(), observed, step=len(observed), remaining_tokens=20000, remaining_seconds=900)


def native_clarify():
    return {
        "decision": "clarify",
        "call": None,
        "question": "Which authorized target profile is needed?",
        "reason_code": "OBSERVED_MODELS_NO_MATCH",
        "candidate_digest": None,
    }


def test_catalog_is_real_definition_projection_with_bounded_purposes():
    definitions = decision.contract.tool_definitions()
    catalog = decision.tool_catalog()
    assert catalog["tool_definitions_digest"] == decision.digest(definitions)
    assert catalog["selection_is_authorization"] is False
    assert [item["name"] for item in catalog["tools"]] == [item["name"] for item in definitions]
    for item, original in zip(catalog["tools"], definitions, strict=True):
        assert item["description"] == original["description"]
        assert item["argument_keys"] == list(original["input_schema"].get("properties", {}))
        assert item["required_argument_keys"] == original["input_schema"].get("required", [])
        assert "input_schema" not in item and "$defs" not in item
    by_name = {item["name"]: item for item in catalog["tools"]}
    assert "目标Agent" in by_name["discover_models"]["purpose"] and "profile_id" in by_name["discover_models"]["purpose"]
    assert "业务工具" in by_name["discover_tools"]["purpose"]
    assert "profile_ref" in by_name["discover_rag"]["purpose"]
    assert "不保存" in by_name["propose_intent"]["purpose"]
    copied = deepcopy(catalog)
    assert copied.pop("catalog_digest") == decision.digest(copied)
    assert decision.tool_catalog_digest() == catalog["catalog_digest"]
    assert len(decision.canonical(catalog).encode()) <= decision.TOOL_CATALOG_MAX_BYTES == 3072


def test_actual_description_changes_propagate_but_excess_catalog_is_not_truncated(monkeypatch):
    original = decision.contract.tool_definitions()
    changed = deepcopy(original)
    changed[0]["description"] += " Additional platform description."
    monkeypatch.setattr(decision.contract, "tool_definitions", lambda: changed)
    assert decision.tool_catalog()["tools"][0]["description"] == changed[0]["description"]
    changed[0]["description"] = "x" * 4000
    with pytest.raises(decision.DecisionError):
        decision.tool_catalog()


def test_guide_reaches_prompt_without_changing_full_user_history_or_baseline():
    original = request()
    original["message"] += " preserve this exact text " * 10
    original["history"] = [{"role": "user", "content": "Earlier user data."}, {"role": "assistant", "content": "Earlier response data."}]
    body = built(original=original)
    before = body.model_dump(mode="json")
    view = decision.prompt_view(body)
    text = decision.prompt(body)
    assert view["protocol"] == decision.PROJECTION_VERSION == "builder-managed-tool-prompt-v3"
    assert view["tool_catalog"] == decision.tool_catalog()
    for item in decision.contract.tool_definitions():
        assert item["description"] in text
    for key in ["message", "history", "baseline"]:
        assert view["request"][key] == original[key]
    assert body.model_dump(mode="json") == before
    copied = deepcopy(view)
    assert copied.pop("projection_digest") == decision.digest(copied)


def test_guide_does_not_change_schema_gate_compiler_or_tool_authority():
    from test_builder_declarative_v6_integration import intent

    for observed in [[], observations()[:1], observations()]:
        current, old = built(observed=observed), built(previous, observed=observed)
        assert decision.decision_schema(current) == previous.decision_schema(old)
        assert decision.sampling_schema(current) == previous.sampling_schema(old)
        assert current.plan_input.model_dump(mode="json") == old.plan_input.model_dump(mode="json")
    draft, _ = decision.compile_observed_intent(intent(), request(), observations()[:1])
    old_draft, _ = previous.compile_observed_intent(intent(), request(), observations()[:1])
    assert draft.model_dump(mode="json") == old_draft.model_dump(mode="json")
    assert decision.parse_decision(json.dumps(native_clarify()), built()) == native_clarify()
    with pytest.raises(decision.DecisionError):
        decision.parse_decision(json.dumps(native_clarify()), built(observed=observations()[:1]))


def test_substituted_native_actual_prompt_and_catalog_hashes_are_bound(monkeypatch, tmp_path):
    spec = builder_model14.manifest()
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", decision.POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", builder_model14.MODEL)
    monkeypatch.setattr(builder_model14, "verify", lambda: spec)
    monkeypatch.setattr(builder_model14, "root", lambda: tmp_path)
    monkeypatch.setattr(decision.engine, "_inference_slot", nullcontext)
    monkeypatch.setattr(decision.engine, "_snapshot", lambda source, dest, spec: dest.mkdir())
    seen = []
    expected_catalog = decision.tool_catalog()
    guide_calls = []

    def guide_once():
        guide_calls.append(True)
        assert len(guide_calls) == 1, "One inference must bind the one actual prompt guide"
        return deepcopy(expected_catalog)

    monkeypatch.setattr(decision, "tool_catalog", guide_once)

    def substitute(argv, env):
        if "--ids" in argv:
            seen.append(Path(argv[argv.index("-f") + 1]).read_text())
            return SimpleNamespace(returncode=0, stdout="[1,2,3]", stderr="")
        assert Path(argv[argv.index("-f") + 1]).read_text() == seen[0]
        return SimpleNamespace(
            returncode=0, stdout=json.dumps(native_clarify()), stderr="prompt eval time = 1 ms / 3 tokens\neval time = 1 ms / 20 runs"
        )

    monkeypatch.setattr(decision.engine, "_run", substitute)
    result = decision.generate_decision(built())
    evidence = result["evidence"]
    assert evidence["prompt_sha256"] == hashlib.sha256(seen[0].encode()).hexdigest()
    assert evidence["tool_catalog_version"] == decision.TOOL_CATALOG_VERSION
    assert evidence["tool_catalog_digest"] == expected_catalog["catalog_digest"]
    assert len(guide_calls) == 1
    assert evidence["tool_definitions_digest"] == decision.digest(decision.contract.tool_definitions())
    assert evidence["schema_sha256"] == evidence["sampling_schema_sha256"]
    assert evidence["postprocessing_repair"] is False and evidence["model_decision"] == native_clarify()


def test_whole_prompt_budget_failure_never_dispatches_model_or_truncates(monkeypatch, tmp_path):
    spec = builder_model14.manifest()
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", decision.POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", builder_model14.MODEL)
    monkeypatch.setattr(builder_model14, "verify", lambda: spec)
    monkeypatch.setattr(builder_model14, "root", lambda: tmp_path)
    monkeypatch.setattr(decision.engine, "_inference_slot", nullcontext)
    monkeypatch.setattr(decision.engine, "_snapshot", lambda source, dest, spec: dest.mkdir())
    calls = []

    def tokenize_only(argv, env):
        calls.append(argv)
        assert "--ids" in argv
        assert Path(argv[argv.index("-f") + 1]).read_text() == decision.prompt(built())
        return SimpleNamespace(returncode=0, stdout=json.dumps([1] * 4090), stderr="")

    monkeypatch.setattr(decision.engine, "_run", tokenize_only)
    with pytest.raises(decision.DecisionError):
        decision.infer_once(built())
    assert len(calls) == 1
