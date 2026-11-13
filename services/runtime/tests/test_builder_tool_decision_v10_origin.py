"""Additional origin/sampling boundary checks; no model or tokenizer execution."""

import hashlib
import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.execution import builder_managed_profiles as profiles
from runtime.execution import builder_model14
from runtime.execution import builder_tool_decision_v9 as old
from runtime.execution import builder_tool_decision_v10 as current


def request():
    return {"message": "Create the requested agent.", "history": [], "baseline": None, "capabilities": None}


def read_body(module):
    return module.build_input(
        request(),
        [{"tool_name": "read_current_draft", "result": {"baseline": None}}],
        step=1,
        remaining_tokens=20000,
        remaining_seconds=900,
    )


def tool_choice(query):
    return {
        "decision": "tool_call",
        "call": {"name": "discover_rag", "arguments": {"query": query}},
        "question": None,
        "reason_code": None,
        "candidate_digest": None,
    }


def test_profiles_resolve_actual_version_module_and_rejection_type(monkeypatch):
    for version, module in [("managed-builder-v1", old), ("managed-builder-v2", current)]:
        monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", module.POLICY)
        selected = profiles.current()
        assert selected.version == version
        assert selected.decision is module
        assert profiles.for_execution(version).decision.CandidateRejected is module.CandidateRejected
    assert old.CandidateRejected is not current.CandidateRejected
    with pytest.raises(ValueError):
        profiles.for_execution("managed-builder-v1")
    monkeypatch.delenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY")
    with pytest.raises(ValueError):
        profiles.current()
    assert profiles.by_version("managed-builder-v1").decision is old
    assert profiles.by_version("managed-builder-v2").decision is current


def test_sampling_schema_relaxation_never_relaxes_decision_length_validation():
    from jsonschema import Draft202012Validator

    body = read_body(current)
    within, too_long = tool_choice("字" * 2000), tool_choice("字" * 2001)
    assert current.parse_decision(json.dumps(within), body) == within
    Draft202012Validator(current.sampling_schema(body)).validate(too_long)
    with pytest.raises(current.DecisionError):
        current.parse_decision(json.dumps(too_long), body)
    assert current.sampling_schema(body)["$defs"]["HarnessSet"]["properties"]["value"]["anyOf"][0]["maxLength"] == 128


def test_actual_sample_file_and_all_three_evidence_hashes_are_bound(monkeypatch, tmp_path):
    body = read_body(current)
    spec = builder_model14.manifest()
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", current.POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", builder_model14.MODEL)
    monkeypatch.setattr(builder_model14, "verify", lambda: spec)
    monkeypatch.setattr(builder_model14, "root", lambda: tmp_path)
    monkeypatch.setattr(current.engine, "_inference_slot", nullcontext)
    monkeypatch.setattr(current.engine, "_snapshot", lambda source, dest, spec: dest.mkdir())
    seen = []

    def substituted_engine(argv, env):
        if "--ids" in argv:
            return SimpleNamespace(returncode=0, stdout="[1,2,3]", stderr="")
        text = Path(argv[argv.index("--json-schema-file") + 1]).read_text()
        seen.append(text)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(tool_choice("document.txt")),
            stderr="prompt eval time = 1 ms / 3 tokens\neval time = 1 ms / 20 runs",
        )

    monkeypatch.setattr(current.engine, "_run", substituted_engine)
    result = current.generate_decision(body)
    evidence = result["evidence"]
    expected_sample = current.planner.sampling_schema_text(current.sampling_schema(body))
    expected_full = current.planner.sampling_schema_text(current.decision_schema(body))
    assert seen == [expected_sample]
    assert evidence["schema_sha256"] == evidence["sampling_schema_sha256"] == hashlib.sha256(expected_sample.encode()).hexdigest()
    assert evidence["validation_schema_sha256"] == hashlib.sha256(expected_full.encode()).hexdigest()
    assert evidence["validation_schema_sha256"] != evidence["sampling_schema_sha256"]
    assert evidence["sampling_adaptation_policy"] == current.SAMPLING_ADAPTATION_POLICY
    assert evidence["postprocessing_repair"] is False
    assert evidence["model_decision"] == tool_choice("document.txt")
    assert "model_operations" not in evidence


def test_legacy_input_canonical_and_system_unchanged_by_v10_adaptation():
    old_body, new_body = read_body(old), read_body(current)
    assert old_body.model_dump(mode="json") == new_body.model_dump(mode="json")
    assert old.canonical(old_body.plan_input.model_dump(mode="json")) == current.canonical(new_body.plan_input.model_dump(mode="json"))
    full_before = current.canonical(current.decision_schema(new_body))
    current.sampling_schema(new_body)
    assert current.canonical(current.decision_schema(new_body)) == full_before
    assert "未观察必须先调用相应discover" in current.SYSTEM
    assert "目录未观察、无匹配或不兼容时" in old.SYSTEM
    assert old.POLICY == "builder-managed-tool-decision-v9"
