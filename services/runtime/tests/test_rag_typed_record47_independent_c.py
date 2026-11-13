"""Independent typed representation proof; fake NLI only, original D04 cases."""

import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.rag import faithfulness_typed_record_v1 as check
from runtime.rag import neural_models, semantic_models

ROOT = Path(__file__).resolve().parents[3]
C = json.loads((ROOT / "services/runtime/tests/data/rag-typed-record-d04-diagnostic-frozen.json").read_text())
MODEL = C["model_locks"]["semantic"]["manifest_digest"]


@pytest.fixture
def fake(monkeypatch):
    seen = []

    def infer(pairs, model):
        assert model == MODEL
        seen.append(list(pairs))
        return [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]

    def forbidden(*args, **kwargs):
        raise AssertionError("Independent tests must never invoke real NLI")

    monkeypatch.setattr(semantic_models, "infer_many", forbidden)
    backend = SimpleNamespace(verify_model=lambda _: C["model_locks"]["semantic"], infer_many=infer)
    monkeypatch.setattr(check, "_models", lambda: backend)
    monkeypatch.setattr(neural_models, "model_catalog", lambda: {"available": True, "embedding": C["model_locks"]["embedding"]})
    monkeypatch.setattr(neural_models, "embed_texts", lambda texts: [[1.0, 0.0] for _ in texts])
    return backend, seen


def run(case):
    citations = [{"text": t, "chunk_sha256": sha256(t.encode()).hexdigest()} for t in case.get("sources", [case["source"]])]
    return check.evaluate(case["answer"], citations, case["query"], expected_answer=case.get("expected_answer"), model_digest=MODEL)


def reconstruct(serialization, text):
    assert serialization["derived_not_original_source_span"] is True and serialization["uses_answer_values"] is False
    expected_fixed = {"possessive": "的", "copula": "是", "sentence-stop": "。"}
    cursor = 0
    value = ""
    for segment in serialization["origin_segments"]:
        assert segment["output_start"] == cursor
        if segment["origin"] == "source-field":
            field = serialization["source_fields"][segment["field_name"]]
            assert segment["source_span"] == field
            raw = text[field["start"] : field["end"]]
            assert sha256(raw.encode()).hexdigest() == field["sha256"]
        else:
            assert segment["origin"] == "fixed-policy-grammar"
            raw = expected_fixed[segment["literal_id"]]
        assert len(raw) == segment["output_end"] - segment["output_start"]
        assert sha256(raw.encode()).hexdigest() == segment["sha256"]
        value += raw
        cursor = segment["output_end"]
    assert cursor == serialization["output_length"] and sha256(value.encode()).hexdigest() == serialization["derived_premise_sha256"]
    return value


@pytest.mark.parametrize("case", C["cases"], ids=lambda c: c["case_id"])
def test_original40_inputs_scope_reference_and_pollution_never_bypass(fake, case):
    r = run(case)
    assert r["passed"] is case["expected_pass"], r["reason_codes"]
    assert r["schema"] == "local-rag-typed-record-nli-evaluation-v1"


def test_source_only_fixed_serialization_full_claim_and_every_character_origin(fake):
    case = C["cases"][0]
    r = run(case)
    p = r["claims"][0]["evidence"][0]["coverage_proof"]
    canonical = reconstruct(p["canonical_serialization"], case["source"])
    assert canonical == "澄湾站点的复核等待期是23天。"
    assert p["canonical_serialization"]["source_full_span"] == {
        "start": 0,
        "end": len(case["source"]),
        "sha256": sha256(case["source"].encode()).hexdigest(),
    }
    assert any((canonical, "澄湾站点的复核等待期是23天。") in batch for batch in fake[1])
    cursor = 0
    for region in p["canonical_serialization"]["source_full_coverage_regions"]:
        assert region["start"] == cursor
        assert sha256(case["source"][region["start"] : region["end"]].encode()).hexdigest() == region["sha256"]
        cursor = region["end"]
    assert cursor == len(case["source"])


def test_wrong_answer_quantity_is_never_canonical_source_value(fake):
    case = next(v for v in C["cases"] if v["case_id"] == "P47-C-RAG-N01")
    r = run(case)
    assert r["passed"] is False
    p = r["claims"][0]["evidence"][0]["coverage_proof"]
    assert reconstruct(p["canonical_serialization"], case["source"]) == "澄湾站点的复核等待期是23天。"
    assert all("24天" not in premise for batch in fake[1] for premise, hypothesis in batch)


def test_raw_whole_and_atom_contradiction_retained_but_only_full_canonical_nli_decides(fake):
    backend, _ = fake

    def infer(pairs, model):
        return [
            {"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01}
            if p == "澄湾站点的复核等待期是23天。"
            else {"entailment": 0.01, "neutral": 0.09, "contradiction": 0.90}
            for p, h in pairs
        ]

    backend.infer_many = infer
    r = run(C["cases"][0])
    assert r["passed"] is True
    e = r["claims"][0]["evidence"][0]
    assert all(c["decision_eligible"] is False for c in e["whole_claim_candidates"] + e["atomic_candidates"])
    assert len(e["decision_candidates"]) == 1 and e["decision_candidates"][0]["not_original_source_span"] is True
    assert "MODEL_RAW_CANONICAL_DISAGREEMENT" in e["audit_flags"]


@pytest.mark.parametrize(
    "scores", [{"entailment": 0.79, "neutral": 0.20, "contradiction": 0.01}, {"entailment": 0.8, "neutral": 0.09, "contradiction": 0.11}]
)
def test_new_canonical_threshold_failure_cannot_be_overridden_by_literalproof(fake, scores):
    fake[0].infer_many = lambda pairs, model: [scores for _ in pairs]
    assert run(C["cases"][0])["passed"] is False
