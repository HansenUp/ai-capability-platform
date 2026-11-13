"""Source-only representation and quality gates; no real NLI or embedding calls."""

import json
from hashlib import sha256
from types import SimpleNamespace

import pytest

from runtime.rag import faithfulness_typed_record_v1 as check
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
        return [
            {"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01}
            if "的" in premise and "\n" not in premise
            else {"entailment": 0.171776, "neutral": 0.0341307, "contradiction": 0.7940933}
            for premise, _ in pairs
        ]

    backend = SimpleNamespace(verify_model=lambda digest: {"manifest_digest": digest, "model_id": "synthetic-only"}, infer_many=infer)
    monkeypatch.setattr(check, "_models", lambda: backend)
    monkeypatch.setattr(neural_models, "model_catalog", lambda: {"available": True, "embedding": {"manifest_digest": "e" * 64}})
    monkeypatch.setattr(neural_models, "embed_texts", lambda texts: [[1.0, 0.0], [1.0, 0.0]])
    return backend, calls


def run(answer=ANSWER, text=SOURCE, query=QUERY, expected=None, citations=None):
    return check.evaluate(answer, citations or [source(text)], query, expected, model_digest=MODEL)


def reconstruct(serialization, text):
    out = ""
    fixed = {"possessive": "的", "copula": "是", "sentence-stop": "。"}
    for piece in serialization["origin_segments"]:
        assert piece["output_start"] == len(out)
        if piece["origin"] == "source-field":
            span = piece["source_span"]
            raw = text[span["start"] : span["end"]]
        else:
            assert piece["origin"] == "fixed-policy-grammar"
            raw = fixed[piece["literal_id"]]
        assert piece["sha256"] == sha256(raw.encode()).hexdigest()
        out += raw
        assert piece["output_end"] == len(out)
    assert sha256(out.encode()).hexdigest() == serialization["derived_premise_sha256"]
    return out


def test_fixed_source_only_template_complete_origin_and_raw_audit(models):
    result = run()
    assert result["passed"] and result["decision_mode"] == "typed-record-canonical"
    edge = result["claims"][0]["evidence"][0]
    proof = edge["coverage_proof"]
    record = proof["canonical_serialization"]
    assert record["uses_answer_values"] is False and record["derived_not_original_source_span"] is True
    assert reconstruct(record, SOURCE) == "澄湾站点的复核等待期是23天。"
    cursor = 0
    for region in record["source_full_coverage_regions"]:
        assert region["start"] == cursor
        assert sha256(SOURCE[region["start"] : region["end"]].encode()).hexdigest() == region["sha256"]
        cursor = region["end"]
    assert cursor == len(SOURCE)
    assert len(record["origin_segments"]) == 6
    assert edge["decision_candidates"][0]["verdict"] == "supported"
    assert edge["atomic_candidates"][0]["decision_eligible"] is False
    assert edge["atomic_candidates"][0]["probabilities"]["contradiction"] > 0.5
    assert any(c["probabilities"]["contradiction"] > 0.5 for c in edge["whole_claim_candidates"])
    assert "MODEL_RAW_CANONICAL_DISAGREEMENT" in result["audit_flags"]
    assert "澄湾" not in json.dumps(result, ensure_ascii=False)


def test_wrong_answer_value_cannot_flow_back_into_source_serialization(models):
    result = run(answer=ANSWER.replace("23", "24"))
    assert not result["passed"]
    record = result["claims"][0]["evidence"][0]["coverage_proof"]["canonical_serialization"]
    assert reconstruct(record, SOURCE) == "澄湾站点的复核等待期是23天。"
    assert "QUANTITY_OR_UNIT_UNSUPPORTED" in result["claims"][0]["evidence"][0]["decision_candidates"][0]["guards"]


def test_fixed_template_does_not_fallback_when_its_real_nli_is_low(models):
    models[0].infer_many = lambda pairs, model: [{"entailment": 0.79, "neutral": 0.20, "contradiction": 0.01} for _ in pairs]
    result = run()
    assert not result["passed"]
    assert result["claims"][0]["evidence"][0]["decision_candidates"][0]["verdict"] == "unknown"


@pytest.mark.parametrize(
    "text",
    [
        SOURCE + "仅工作日适用。\n",
        SOURCE + "额外事实：无需缴费。\n",
        SOURCE.replace("23天。", "若通过复核则23天。"),
        SOURCE.replace("23天。", "不超过23天。"),
        SOURCE.replace("23天。", "23天。\n保留期：7天。"),
        SOURCE + "澄湾站点的复核等待期是31天。\n",
        SOURCE.replace("公开合成资料｜", "不确定的标题｜"),
    ],
)
def test_source_full_coverage_does_not_omit_conditions_or_extra_fields(models, text):
    models[0].infer_many = lambda pairs, model: [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]
    assert not run(text=text)["passed"]


@pytest.mark.parametrize(
    "answer,query",
    [
        (ANSWER.replace("澄湾", "霁川"), QUERY),
        (ANSWER.replace("天", "小时"), QUERY),
        (ANSWER.replace("是23", "不是23"), QUERY),
        (ANSWER.replace("23天", "23天且免费"), QUERY),
        (ANSWER, "若按工作日计算" + QUERY),
        (ANSWER, QUERY.replace("天？", "小时？")),
        ("根据资料[1]\n" + ANSWER, QUERY),
    ],
)
def test_wrong_scope_unit_extra_claim_or_query_cannot_be_covered_by_canonical(models, answer, query):
    models[0].infer_many = lambda pairs, model: [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]
    assert not run(answer=answer, query=query)["passed"]


def test_reference_is_independently_grounded_and_full_claims_both_directions(models):
    result = run(expected="澄湾站点的复核等待期为23天。")
    assert result["passed"]
    sem = result["semantic_reference"]
    assert len(sem["source_evidence"]) == 1
    assert sem["source_evidence"][0]["decision_candidate"]["verdict"] == "supported"
    assert all(d["verdict"] == "supported" for d in sem["directions"])
    assert all(
        next(c for c in d["candidates"] if c["selected"])["atomic_audit_evidence"]["verdict"] != "supported" for d in sem["directions"]
    )
    assert not run(expected="澄湾站点的复核等待期为24天。")["passed"]
    assert not run(expected="澄湾站点的复核等待期为23天且免费。")["passed"]


def test_generalized_same_microformat_uses_source_values_and_fields(models):
    text = "标题：霁川站点\n保存期：7天。\n"
    result = run(answer="霁川站点的保存期是7天[1]。", text=text, query="霁川站点的保存期是多少天？")
    assert result["passed"]
    assert reconstruct(result["claims"][0]["evidence"][0]["coverage_proof"]["canonical_serialization"], text) == "霁川站点的保存期是7天。"


def test_missing_batch_never_becomes_literal_or_derived_premise_pass(models):
    models[0].infer_many = lambda pairs, model: []
    result = run()
    assert not result["passed"] and not result["pair_budget"]["model_output_complete"]
