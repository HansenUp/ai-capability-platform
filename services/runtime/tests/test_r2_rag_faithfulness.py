"""Scorer contract tests and a separate actual-model authored challenge benchmark."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.rag import faithfulness as check
from runtime.rag import neural_models

MODEL = "f" * 64


def source(text: str) -> dict:
    # Production chunks use raw UTF8 SHA, never common.digest(JSON quoted text).
    return {"text": text, "chunk_sha256": hashlib.sha256(text.encode()).hexdigest()}


@pytest.fixture
def classifier_contract(monkeypatch):
    # These are contract/guard unit checks; the separate benchmark below uses
    # actual ONNX predictions and never substitutes successful canned NLI scores.
    monkeypatch.setattr(check, "_models", lambda: SimpleNamespace(
        verify_model=lambda digest: {"manifest_digest": digest, "model_id": "unit-only"},
        infer_many=lambda pairs, digest: [{"entailment": .95, "neutral": .04, "contradiction": .01} for _ in pairs],
    ))
    monkeypatch.setattr(neural_models, "model_catalog", lambda: {"available": True, "embedding": {"manifest_digest": "e" * 64}})
    monkeypatch.setattr(neural_models, "embed_texts", lambda texts: [[1., 0.], [1., 0.]])


@pytest.mark.parametrize("answer", ["设备保修30个月。[1]", "设备享有三十个月的保修服务。[1]"])
def test_contract_preserves_raw_source_hash_and_binds_policy_without_leaking_text(classifier_contract, answer):
    result = check.evaluate(answer, [source("设备保修期限为30个月。")], "设备保修多久？", answer, model_digest=MODEL)
    assert result["passed"]
    assert result["answer_sha256"] == hashlib.sha256(answer.encode()).hexdigest()
    serialized = json.dumps(result, ensure_ascii=False)
    assert "设备" not in serialized
    assert "text" not in serialized and "claim_sha256" in serialized
    assert result["model_digest"] == MODEL and len(result["policy_digest"]) == 64


@pytest.mark.parametrize("premise,answer,reason", [
    ("设备保修30个月。", "设备保修36个月。[1]", "QUANTITY_OR_UNIT_UNSUPPORTED"),
    ("设备保修30天。", "设备保修30个月。[1]", "QUANTITY_OR_UNIT_UNSUPPORTED"),
    ("甲设备保修30个月。", "乙设备保修30个月。[1]", "SYNTHETIC_ENTITY_UNSUPPORTED"),
    ("设备不提供免费维修。", "设备提供免费维修。[1]", "POLARITY_NOT_LITERAL_SUPPORT"),
])
def test_literal_guards_cannot_be_overruled_by_high_nli(classifier_contract, premise, answer, reason):
    result = check.evaluate(answer, [source(premise)], "设备保修多久？", model_digest=MODEL)
    assert not result["passed"] and reason in result["reason_codes"]


def test_each_claim_needs_its_own_sentence_citation(classifier_contract):
    result = check.evaluate("设备保修30个月。设备免费维修。[1]", [source("设备保修30个月。设备免费维修。")],
                            "设备保修多久？", model_digest=MODEL)
    assert not result["passed"] and "CLAIM_CITATION_MISSING_OR_INVALID" in result["reason_codes"]


def test_conjunction_is_not_hidden_by_supported_first_clause(classifier_contract):
    claims = check._claims("设备保修30个月，而且电池终身免费更换[1]。")
    assert len(claims) == 2 and all(refs == [1] for _, refs in claims)
    assert "电池" not in claims[0][0] and "电池" in claims[1][0]


def test_same_source_true_fact_cannot_answer_different_question(classifier_contract):
    result = check.evaluate("设备可免费维修。[1]", [source("设备保修30个月。设备可免费维修。")],
                            "设备保修多久？", "设备可免费维修。[1]", model_digest=MODEL)
    assert not result["passed"] and result["relevance"]["target_passed"] is False
    assert "QUESTION_RELEVANCE_OR_TARGET_UNSUPPORTED" in result["reason_codes"]


def test_warranty_period_context_is_not_a_duration_question(classifier_contract):
    assert check._question_target("设备在保修期间可以免费维修吗？", "设备可免费维修。[1]") == ("cost", True)
    answer = "设备保修30个月。[1]"
    result = check.evaluate(answer, [source("设备保修30个月。设备可免费维修。")],
                            "设备保修期间可以免费维修吗？", answer, model_digest=MODEL)
    assert not result["passed"] and result["relevance"]["question_target"] == "cost"


def test_unparsed_multi_intent_question_abstains_even_with_self_reference(classifier_contract):
    answer = "设备保修30个月。[1]"
    result = check.evaluate(answer, [source("设备保修30个月。设备可免费维修。")],
                            "设备保修多久，以及是否可以免费维修？", answer, model_digest=MODEL)
    assert not result["passed"] and result["relevance"]["question_target"] == "unsupported_multi_intent"


@pytest.mark.parametrize("probabilities", [
    {"entailment": float("nan"), "neutral": 0, "contradiction": 0},
    {"entailment": 1, "neutral": 1, "contradiction": 0},
    {"entailment": .6, "neutral": .3, "contradiction": .1},
])
def test_invalid_or_uncertain_nli_never_passes(classifier_contract, monkeypatch, probabilities):
    model = check._models()
    model.infer_many = lambda pairs, digest: [probabilities for _ in pairs]
    monkeypatch.setattr(check, "_models", lambda: model)
    result = check.evaluate("设备保修30个月。[1]", [source("设备保修30个月。")], "设备保修多久？", model_digest=MODEL)
    assert not result["passed"] and result["status"] == "unknown"


def test_hash_mismatch_and_pair_bounds_reject_before_nli(classifier_contract, monkeypatch):
    model = check._models()
    model.infer_many = lambda *args: pytest.fail("invalid source must precede actual NLI")
    monkeypatch.setattr(check, "_models", lambda: model)
    wrong = source("设备保修30个月。") | {"chunk_sha256": "0" * 64}
    invalid = check.evaluate("设备保修30个月。[1]", [wrong], "设备保修多久？", model_digest=MODEL)
    assert invalid["reason_codes"] == ["SOURCE_HASH_OR_BOUND_INVALID"]
    assert not check.evaluate("。".join(["设备保修30个月[1]"] * 9), [source("设备保修30个月。")],
                              "设备保修多久？", model_digest=MODEL)["passed"]


def test_actual_local_nli_challenge_benchmark(tmp_path):
    from runtime.rag import semantic_models

    try:
        manifest = semantic_models.public_manifest()
        semantic_models.verify_model(manifest["manifest_digest"])
        assert neural_models.model_catalog()["available"]
    except (ValueError, OSError, AssertionError):
        if os.environ.get("RUNTIME_RAG_REQUIRE_SEMANTIC") == "1":
            pytest.fail("required actual NLI and embedding models unavailable")
        pytest.skip("explicit local NLI model preparation required")
    corpus = json.loads((Path(__file__).parent / "data/rag_faithfulness_benchmark.json").read_text())
    rows = []
    for case in corpus["cases"]:
        result = check.evaluate(case["answer"], list(map(source, case["sources"])), case["query"], case["reference"],
                                model_digest=manifest["manifest_digest"])
        rows.append({"id": case["id"], "category": case["category"], "expected_supported": case["expected_supported"],
                     "actual": result})
    counts = {"true_positive": 0, "false_positive": 0, "false_negative_or_abstained": 0, "true_negative_or_abstained": 0}
    for row in rows:
        expected, actual = row["expected_supported"], row["actual"]["passed"]
        counts["true_positive" if expected and actual else "false_positive" if actual else
               "false_negative_or_abstained" if expected else "true_negative_or_abstained"] += 1
    evidence = {"schema": "local-rag-faithfulness-challenge-result-v1", "policy": check.policy(manifest["manifest_digest"]),
                "benchmark_version": corpus["version"], "counts": counts, "cases": rows,
                "scope": "Small authored challenge set, not production accuracy; unknown is an abstention, never a pass"}
    output = Path(os.environ.get("RUNTIME_RAG_FAITHFULNESS_BENCHMARK_OUTPUT", str(tmp_path / "faithfulness-benchmark.json")))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
    assert counts["false_positive"] == 0, counts
    assert counts["true_positive"] >= 2, counts
    assert any(row["actual"]["passed"] and row["category"] == "non_numeric" for row in rows)
