"""Governed coverage/dispatch software tests; NLI and embeddings always explicit fakes."""

import json
from hashlib import sha256
from types import SimpleNamespace

import pytest

from runtime.rag import faithfulness_scoped_atomic_v3 as check
from runtime.rag import neural_models

MODEL = "f" * 64
SOURCE = "公开合成资料｜澄湾站点\n复核等待期：23天。\n本记录只供本地合成测试，不对应真实组织或服务。\n"
QUERY = "澄湾站点的复核等待期是多少天？"
ANSWER = "澄湾站点的复核等待期是23天[1]。"


def source(text=SOURCE):
    return {"text": text, "chunk_sha256": sha256(text.encode()).hexdigest()}


@pytest.fixture
def models(monkeypatch):
    calls = []

    def infer(pairs, model):
        calls.append(pairs)
        # Deliberately reproduce poor whole-context scores, not successful NLI.
        return [
            {"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01}
            if premise.startswith("复核等待期") and hypothesis.startswith("复核等待期")
            else {"entailment": 0.428756, "neutral": 0.02046414, "contradiction": 0.55077986}
            for premise, hypothesis in pairs
        ]

    backend = SimpleNamespace(verify_model=lambda digest: {"manifest_digest": digest, "model_id": "synthetic-only"}, infer_many=infer)
    monkeypatch.setattr(check, "_models", lambda: backend)
    monkeypatch.setattr(neural_models, "model_catalog", lambda: {"available": True, "embedding": {"manifest_digest": "e" * 64}})
    monkeypatch.setattr(neural_models, "embed_texts", lambda texts: [[1.0, 0.0], [1.0, 0.0]])
    return backend, calls


def run(answer=ANSWER, text=SOURCE, query=QUERY, expected=None, citations=None):
    return check.evaluate(answer, citations or [source(text)], query, expected, model_digest=MODEL)


def test_complete_scope_and_original_contiguous_atom_cover_semantics(models):
    result = run()
    assert result["passed"] and result["decision_mode"] == "scoped-atomic"
    edge = result["claims"][0]["evidence"][0]
    proof = edge["coverage_proof"]
    atom = proof["answer_atom_span"]
    assert ANSWER[atom["start"] : atom["end"]] == "复核等待期是23天"
    fact = proof["source_fact_span"]
    assert SOURCE[fact["start"] : fact["end"]] == "复核等待期：23天。\n"
    cursor = proof["answer_claim_span"]["start"]
    for region in proof["coverage_regions"]:
        assert region["start"] == cursor
        assert region["sha256"] == sha256(ANSWER[region["start"] : region["end"]].encode()).hexdigest()
        cursor = region["end"]
    assert cursor == proof["answer_claim_span"]["end"]
    assert "MODEL_WHOLE_ATOM_DISAGREEMENT" in result["audit_flags"]
    assert edge["atomic_candidates"][0]["verdict"] == "supported"
    assert any(c["probabilities"]["contradiction"] > 0.5 for c in edge["whole_claim_candidates"])
    assert all(c["decision_eligible"] is False for c in edge["whole_claim_candidates"])
    serialized = json.dumps(result, ensure_ascii=False)
    assert "澄湾" not in serialized and "23天" not in serialized


def test_mode_fixed_before_scores_whole_high_cannot_override_weak_atom(models):
    backend, _ = models
    backend.infer_many = lambda pairs, model: [
        {"entailment": 0.79, "neutral": 0.20, "contradiction": 0.01}
        if h.startswith("复核等待期")
        else {"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01}
        for _, h in pairs
    ]
    result = run()
    assert not result["passed"] and result["decision_mode"] == "scoped-atomic"
    assert all(c["decision_eligible"] is False for c in result["claims"][0]["evidence"][0]["whole_claim_candidates"])


@pytest.mark.parametrize(
    "answer",
    [
        "霁川站点的复核等待期是23天[1]。",
        "澄湾站点的复核等待期是24天[1]。",
        "澄湾站点的复核等待期是23小时[1]。",
        "澄湾站点的复核等待期不是23天[1]。",
        "澄湾站点的复核等待期最多是23天[1]。",
        "据说澄湾站点的复核等待期是23天[1]。",
        "澄湾站点的复核等待期是23天且免费[1]。",
        "如果符合条件，澄湾站点的复核等待期是23天[1]。",
        "澄湾站点的复核等待期是23[1]天。",
        "澄湾站点的复核等待期是23天[2]。",
        "澄湾站点的复核等待期是23天[1]。额外费用免费[1]。",
    ],
)
def test_scope_quantity_polarity_residual_semantics_never_pass_high_fake_atom(models, answer):
    models[0].infer_many = lambda pairs, model: [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]
    assert not run(answer=answer)["passed"]


@pytest.mark.parametrize(
    "text",
    [
        SOURCE.replace("公开合成资料｜", "任意前缀｜"),
        SOURCE.replace("站点\n", "站点\n背景说明\n"),
        SOURCE.replace("23天。", "23天，特殊情况下24天。"),
        SOURCE + "澄湾站点的复核等待期为31天。\n",
        SOURCE + "主题：霁川站点\n复核等待期：23天。\n",
    ],
)
def test_invalid_title_structure_conditions_or_conflict_do_not_fallback(models, text):
    models[0].infer_many = lambda pairs, model: [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]
    result = run(text=text)
    assert result["decision_mode"] == "scoped-atomic" and not result["passed"]


def test_reference_requires_own_complete_scope_and_both_original_atom_directions(models):
    result = run(expected="澄湾站点的复核等待期为23天。")
    assert result["passed"]
    assert result["semantic_reference"]["status"] == "passed"
    for direction in result["semantic_reference"]["directions"]:
        chosen = next(c for c in direction["candidates"] if c["selected"])
        assert chosen["premise_coverage_proof"]["complete"] and chosen["target_coverage_proof"]["complete"]
        assert chosen["probabilities"]["entailment"] >= 0.8
    assert not run(expected="澄湾站点的复核等待期为23天且免费。")["passed"]
    assert not run(expected="霁川站点的复核等待期为23天。")["passed"]


def test_ordinary_clear_sentence_uses_fixed_whole_mode(models):
    models[0].infer_many = lambda pairs, model: [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]
    result = run(text="澄湾站点的复核等待期为23天。")
    assert result["passed"] and result["decision_mode"] == "whole-claim-v2-r2"
    assert all(e["coverage_proof"] is None for c in result["claims"] for e in c["evidence"])


@pytest.mark.parametrize("fault", ["missing", "nonfinite", "timeout"])
def test_missing_or_invalid_probability_evidence_never_passes(models, fault):
    def bad(pairs, model):
        if fault == "timeout":
            raise TimeoutError("synthetic")
        if fault == "missing":
            return []
        return [{"entailment": float("nan"), "neutral": 0.0, "contradiction": 0.0} for _ in pairs]

    models[0].infer_many = bad
    result = run()
    assert not result["passed"] and not result["pair_budget"]["model_output_complete"]


def test_no_cross_chunk_subject_insertion(models):
    result = run(citations=[source("公开合成资料｜澄湾站点\n"), source("复核等待期：23天。\n")])
    assert not result["passed"]
    assert result["claims"][0]["evidence"][0]["coverage_proof"] is None


@pytest.mark.parametrize(
    "query",
    [
        "若按工作日计算澄湾站点的复核等待期是多少天？",
        "澄湾站点的复核等待期是多少小时？",
        "澄湾站点的复核等待期是多少工作日？",
        "澄湾站点的复核等待期至少是多少天？",
        "除了周末澄湾站点的复核等待期是多少天？",
        "澄湾站点的复核等待期是多少天以及费用多少？",
    ],
)
def test_closed_query_coverage_never_discards_condition_unit_or_extra_intent(models, query):
    models[0].infer_many = lambda pairs, model: [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]
    result = run(query=query)
    assert not result["passed"]
    assert result["claims"][0]["evidence"][0]["coverage_proof"] is None


def test_query_and_full_original_answer_offsets_cover_every_character(models):
    answer = "\n" + ANSWER + "\n"
    result = run(answer=answer)
    assert result["passed"]
    proof = result["claims"][0]["evidence"][0]["coverage_proof"]
    for key, text in [("query_coverage_regions", QUERY), ("answer_full_coverage_regions", answer)]:
        cursor = 0
        for region in proof[key]:
            assert region["start"] == cursor
            assert sha256(text[region["start"] : region["end"]].encode()).hexdigest() == region["sha256"]
            cursor = region["end"]
        assert cursor == len(text)
    assert proof["requested_unit_sha256"] == proof["source_unit_sha256"] == proof["answer_unit_sha256"]


def test_legacy_claim_segmentation_cannot_hide_original_semantic_prefix(models):
    assert not run(answer="根据资料[1]\n" + ANSWER)["passed"]
