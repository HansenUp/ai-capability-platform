"""Independent complete coverage and original D03 cases. No real model inference."""

import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.rag import faithfulness_scoped_atomic_v3 as check
from runtime.rag import neural_models

ROOT = Path(__file__).resolve().parents[3]
C = json.loads((ROOT / "services/runtime/tests/data/rag-scoped-atomic-d03-diagnostic-frozen.json").read_text())
MODEL = C["model_locks"]["semantic"]["manifest_digest"]


@pytest.fixture
def fake(monkeypatch):
    seen = []

    def infer(pairs, model):
        seen.append(list(pairs))
        return [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]

    backend = SimpleNamespace(verify_model=lambda _: C["model_locks"]["semantic"], infer_many=infer)
    monkeypatch.setattr(check, "_models", lambda: backend)
    monkeypatch.setattr(neural_models, "model_catalog", lambda: {"available": True, "embedding": C["model_locks"]["embedding"]})
    monkeypatch.setattr(neural_models, "embed_texts", lambda texts: [[1.0, 0.0] for _ in texts])
    return backend, seen


def run(case):
    sources = case.get("sources", [case["source"]])
    citations = [{"text": text, "chunk_sha256": sha256(text.encode()).hexdigest()} for text in sources]
    return check.evaluate(case["answer"], citations, case["query"], expected_answer=case.get("expected_answer"), model_digest=MODEL)


@pytest.mark.parametrize("case", C["cases"], ids=lambda c: c["case_id"])
def test_all_frozen_sources_proof_and_reference_boundaries(fake, case):
    r = run(case)
    assert r["passed"] is case["expected_pass"], r["reason_codes"]
    assert r["schema"] == "local-rag-scoped-atomic-evaluation-v1"


def test_exact_claim_region_coverage_is_reconstructable_from_original_text(fake):
    case = C["cases"][0]
    r = run(case)
    edge = r["claims"][0]["evidence"][0]
    p = edge["coverage_proof"]
    assert p["complete"] is True
    claim = p["answer_claim_span"]
    cursor = claim["start"]
    for region in p["coverage_regions"]:
        assert region["start"] == cursor
        assert sha256(case["answer"][region["start"] : region["end"]].encode()).hexdigest() == region["sha256"]
        cursor = region["end"]
    assert cursor == claim["end"]
    fact = p["source_fact_span"]
    atom = p["answer_atom_span"]
    assert case["source"][fact["start"] : fact["end"]] == "复核等待期：23天。\n"
    assert case["answer"][atom["start"] : atom["end"]] == "复核等待期是23天"


def test_whole_atom_disagreement_is_predeclared_audit_not_score_mode_switch(fake):
    backend, _ = fake

    def scores(pairs, model):
        return [
            {"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01}
            if p.startswith("复核等待期：")
            else {"entailment": 0.01, "neutral": 0.09, "contradiction": 0.90}
            for p, h in pairs
        ]

    backend.infer_many = scores
    r = run(C["cases"][0])
    assert r["passed"] is True and r["decision_mode"] == "scoped-atomic"
    e = r["claims"][0]["evidence"][0]
    assert "MODEL_WHOLE_ATOM_DISAGREEMENT" in e["audit_flags"]
    assert e["whole_claim_candidates"] and e["atomic_candidates"]
    assert all(v["decision_eligible"] is False for v in e["whole_claim_candidates"])


@pytest.mark.parametrize(
    "scores", [{"entailment": 0.79, "neutral": 0.20, "contradiction": 0.01}, {"entailment": 0.8, "neutral": 0.09, "contradiction": 0.11}]
)
def test_atom_threshold_still_binding_under_complete_literal_record(fake, scores):
    backend, _ = fake
    backend.infer_many = lambda pairs, model: [scores for _ in pairs]
    assert run(C["cases"][0])["passed"] is False


def test_full_query_and_answer_coverage_and_unit_proofs_use_original_offsets(fake):
    case = C["cases"][0]
    r = run(case)
    p = r["claims"][0]["evidence"][0]["coverage_proof"]
    for key, text, regions_key in [
        ("query_span", case["query"], "query_coverage_regions"),
        ("answer_full_span", case["answer"], "answer_full_coverage_regions"),
    ]:
        assert p[key] == {"start": 0, "end": len(text), "sha256": sha256(text.encode()).hexdigest()}
        cursor = 0
        for region in p[regions_key]:
            assert region["start"] == cursor
            assert sha256(text[region["start"] : region["end"]].encode()).hexdigest() == region["sha256"]
            cursor = region["end"]
        assert cursor == len(text)
    assert p["source_unit_sha256"] == p["answer_unit_sha256"] == p["requested_unit_sha256"] == sha256("天".encode()).hexdigest()
    assert case["query"][p["query_subject_span"]["start"] : p["query_subject_span"]["end"]] == "澄湾站点"
    assert case["query"][p["query_relation_span"]["start"] : p["query_relation_span"]["end"]] == "复核等待期"
    encoded = json.dumps(r, ensure_ascii=False)
    assert "澄湾站点" not in encoded and "复核等待期：23天" not in encoded


@pytest.mark.parametrize("answer", ["根据资料，澄湾站点的复核等待期是23天[1]。", "仅工作日。澄湾站点的复核等待期是23天[1]。"])
def test_semantic_prefix_outside_claim_row_is_not_discarded(fake, answer):
    assert run({**C["cases"][0], "answer": answer})["passed"] is False
