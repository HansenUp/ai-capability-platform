"""Independent frozen public positive/negative/unknown, all NLI/embedding synthetic."""

import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.rag import faithfulness_v2 as policy
from runtime.rag import neural_models

ROOT = Path(__file__).resolve().parents[3]
FROZEN = json.loads((ROOT / "services/runtime/tests/data/section47-independent-criteria-c-20261110.json").read_text())
CASES = FROZEN["cases"]
MODEL = FROZEN["model_locks"]["semantic"]["manifest_digest"]


@pytest.fixture
def controlled_models(monkeypatch):
    calls = []

    def infer(pairs, model):
        assert model == MODEL
        calls.append(list(pairs))
        return [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]

    backend = SimpleNamespace(verify_model=lambda value: FROZEN["model_locks"]["semantic"], infer_many=infer)
    monkeypatch.setattr(policy, "_models", lambda: backend)
    monkeypatch.setattr(neural_models, "model_catalog", lambda: {"available": True, "embedding": FROZEN["model_locks"]["embedding"]})
    monkeypatch.setattr(neural_models, "embed_texts", lambda texts: [[1.0, 0.0] for _ in texts])
    return backend, calls


def run(case):
    text = case.get("source", FROZEN["original_rag05_input"]["txt"])
    return policy.evaluate(
        case.get("answer", "澄湾站点的复核等待期是23天[1]。"),
        [{"text": text, "chunk_sha256": sha256(text.encode()).hexdigest()}],
        case.get("query", FROZEN["original_rag05_input"]["query"]),
        model_digest=MODEL,
    )


@pytest.mark.parametrize("case", [c for c in CASES if c["kind"] == "positive"], ids=lambda c: c["case_id"])
def test_frozen_positive_requires_threshold_and_exact_original_spans(controlled_models, case):
    result = run(case)
    assert result["passed"] is True, result["reason_codes"]
    for premise in result["source_premises"]:
        reconstructed = case["source"][premise["start"] : premise["end"]]
        assert premise["text_sha256"] == sha256(reconstructed.encode()).hexdigest()
        assert "text" not in premise and "scope_subject" not in premise
        assert any(pair[0] == reconstructed for batch in controlled_models[1] for pair in batch)
    assert result["pair_budget"]["requested"] == len(result["pair_evidence"])
    assert result["pair_budget"]["model_output_complete"]
    for claim in result["claims"]:
        for edge in claim["evidence"]:
            assert len(edge["candidates"]) == len(result["source_premises"])
            assert sum(c["selected"] for c in edge["candidates"]) == 1
            assert all(c["probabilities"] is not None and "selection_reason" in c for c in edge["candidates"])


@pytest.mark.parametrize("case", [c for c in CASES if c["kind"] != "positive" and "source" in c], ids=lambda c: c["case_id"])
def test_frozen_negative_unknown_never_pass_even_fake_model_entails_every_pair(controlled_models, case):
    result = run(case)
    assert result["passed"] is False, result
    assert result["status"] in {"failed", "unknown"}


@pytest.mark.parametrize(
    "scores",
    [
        {"entailment": 0.79, "neutral": 0.20, "contradiction": 0.01},
        {"entailment": 0.8, "neutral": 0.09, "contradiction": 0.11},
        {"entailment": float("nan"), "neutral": 0.0, "contradiction": 0.0},
        {"entailment": 0.9, "neutral": 0.9, "contradiction": 0.0},
    ],
)
def test_exact_fact_cannot_override_weak_or_invalid_nli(controlled_models, scores):
    backend, _ = controlled_models
    backend.infer_many = lambda pairs, model: [scores for _ in pairs]
    assert run(CASES[0])["passed"] is False


@pytest.mark.parametrize("fault", ["missing", "duplicate", "exception"])
def test_pair_batch_unknown_cannot_be_selected_as_pass(controlled_models, fault):
    backend, _ = controlled_models

    def broken(pairs, model):
        if fault == "exception":
            raise TimeoutError("Independent NLI timeout")
        rows = [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]
        return rows[:-1] if fault == "missing" else rows + rows[:1]

    backend.infer_many = broken
    r = run(CASES[0])
    assert not r["passed"] and r["status"] == "unknown"


def test_legacy_policy_cannot_be_reinterpreted_by_new_selector(controlled_models):
    with pytest.raises(ValueError):
        policy.policy(MODEL, "cited-claims-nli-v1")
    assert policy.policy(MODEL)["thresholds"] == FROZEN["thresholds"]


def test_wrong_source_hash_never_reaches_nli(controlled_models):
    _, calls = controlled_models
    text = FROZEN["original_rag05_input"]["txt"]
    result = policy.evaluate(
        "澄湾站点复核等待期23天[1]。",
        [{"text": text, "chunk_sha256": "0" * 64}],
        FROZEN["original_rag05_input"]["query"],
        model_digest=MODEL,
    )
    assert not result["passed"] and result["status"] == "unknown" and calls == []


def test_candidate_budget_overflow_keeps_all_hashpairs_without_inference(controlled_models):
    _, calls = controlled_models
    citations = []
    for group in ["甲", "乙", "丙"]:
        text = "".join("澄湾站点复核等待期为23天备注" + group + str(i) + "。" for i in range(8))
        citations.append({"text": text, "chunk_sha256": sha256(text.encode()).hexdigest()})
    answer = "澄湾站点复核等待期23天[1][2][3]。澄湾站点复核等待期为23天[1][2][3]。澄湾站点复核等待期是23天[1][2][3]。"
    result = policy.evaluate(answer, citations, FROZEN["original_rag05_input"]["query"], model_digest=MODEL)
    assert not result["passed"] and result["status"] == "unknown" and calls == []
    assert result["pair_budget"]["requested"] > 48
    assert len(result["pair_evidence"]) == result["pair_budget"]["requested"]
    assert all("premise_text" not in row and "hypothesis_text" not in row for row in result["pair_evidence"])


def test_every_cited_source_needs_support_not_only_good_first_source(controlled_models):
    good = FROZEN["original_rag05_input"]["txt"]
    bad = "霁川站点的复核等待期为23天。"
    citations = [{"text": t, "chunk_sha256": sha256(t.encode()).hexdigest()} for t in [good, bad]]
    result = policy.evaluate("澄湾站点的复核等待期为23天[1][2]。", citations, FROZEN["original_rag05_input"]["query"], model_digest=MODEL)
    assert not result["passed"]


def test_reference_both_directions_and_all_pair_evidence_are_not_best_only(controlled_models):
    text = FROZEN["original_rag05_input"]["txt"]
    r = policy.evaluate(
        "澄湾站点复核等待期为23天[1]。",
        [{"text": text, "chunk_sha256": sha256(text.encode()).hexdigest()}],
        FROZEN["original_rag05_input"]["query"],
        expected_answer="澄湾站点复核等待期为24天[1]。",
        model_digest=MODEL,
    )
    assert not r["passed"]
    directions = r["semantic_reference"]["directions"]
    assert {d["direction"] for d in directions} == {"reference_to_answer", "answer_to_reference"}
    assert all(d["candidates"] for d in directions)
    assert len(r["pair_evidence"]) == r["pair_budget"]["requested"]
