"""Independent r2 finite-prefix/candidate append boundaries, all inference synthetic."""

import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.rag import faithfulness_v2 as legacy
from runtime.rag import faithfulness_v2_r2 as policy
from runtime.rag import neural_models

ROOT = Path(__file__).resolve().parents[3]
C = json.loads((ROOT / "services/runtime/tests/data/rag-quality-v2-r2-diagnostic-frozen.json").read_text())
MODEL = C["model_locks"]["semantic"]["manifest_digest"]


@pytest.fixture
def fake(monkeypatch):
    seen = []

    def infer(pairs, model):
        seen.append(list(pairs))
        return [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]

    backend = SimpleNamespace(verify_model=lambda _: C["model_locks"]["semantic"], infer_many=infer)
    monkeypatch.setattr(policy, "_models", lambda: backend)
    monkeypatch.setattr(legacy, "_models", lambda: backend)
    monkeypatch.setattr(neural_models, "model_catalog", lambda: {"available": True, "embedding": C["model_locks"]["embedding"]})
    monkeypatch.setattr(neural_models, "embed_texts", lambda texts: [[1.0, 0.0] for _ in texts])
    return backend, seen


def source(case):
    return {"text": case["source"], "chunk_sha256": sha256(case["source"].encode()).hexdigest()}


def evaluate(case):
    return policy.evaluate(case["answer"], [source(case)], case["query"], model_digest=MODEL)


@pytest.mark.parametrize("case", C["cases"], ids=lambda c: c["case_id"])
def test_frozen_r2_positives_negatives_and_unknown(fake, case):
    r = evaluate(case)
    assert r["passed"] is case["expected_pass"], r["reason_codes"]
    assert r["policy_revision"] == 2
    for p in r["source_premises"]:
        text = case["source"][p["start"] : p["end"]]
        assert sha256(text.encode()).hexdigest() == p["text_sha256"]
        assert "text" not in p


def test_original_candidates_retained_and_new_span_appended_independent_of_scores(fake):
    case = C["cases"][0]
    old, _ = legacy.source_premises(source(case), 1)
    new, _ = policy.source_premises(source(case), 1)
    assert new[: len(old)] == old and len(new) == len(old) + 1
    appended = new[-1]
    assert appended["kind"] == "adjacent-subject-duration-fact-v2-r2"
    assert appended["start"] == case["source"].index("澄湾站点")
    assert appended["text"] == "澄湾站点\n复核等待期：23天。\n"
    assert appended["text"] == case["source"][appended["start"] : appended["end"]]
    r = evaluate(case)
    assert len(r["source_premises"]) == len(new)
    assert len(r["pair_evidence"]) == len(new)


@pytest.mark.parametrize(
    "scores", [{"entailment": 0.79, "neutral": 0.20, "contradiction": 0.01}, {"entailment": 0.80, "neutral": 0.09, "contradiction": 0.11}]
)
def test_new_exact_span_still_needs_unchanged_real_nli_threshold(fake, scores):
    backend, _ = fake
    backend.infer_many = lambda pairs, model: [scores for _ in pairs]
    assert evaluate(C["cases"][0])["passed"] is False


def test_explicit_revision_and_legacy_source_digest_remain_distinct(fake):
    old = legacy.policy(MODEL)
    new = policy.policy(MODEL)
    assert new["policy_revision"] == 2 and old.get("policy_revision") is None
    assert old["policy_digest"] != new["policy_digest"]
    assert old["thresholds"] == new["thresholds"] == C["thresholds"]
    assert (
        sha256((ROOT / "services/runtime/src/runtime/rag/faithfulness_v2.py").read_bytes()).hexdigest()
        == "0010eb9ff6e2d5c55548330baa5101961273a911f7b040707598fcec4b640da3"
    )
