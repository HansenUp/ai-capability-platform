"""V2 contract/software boundaries. All model calls are explicit fakes, not NLI admission."""

from hashlib import sha256
from types import SimpleNamespace

import pytest

from runtime.rag import faithfulness as v1
from runtime.rag import faithfulness_v2_r2 as check
from runtime.rag import neural_models

MODEL = "f" * 64
TEXT = "公开合成资料｜澄湾站点\n复核等待期：23天。\n本记录只供本地合成测试，不对应真实组织或服务。\n"
QUERY = "澄湾站点的复核等待期是多少天？"
ANSWER = "澄湾站点的复核等待期是23天[1]。"


def source(text=TEXT):
    return {"text": text, "chunk_sha256": sha256(text.encode()).hexdigest()}


@pytest.fixture
def fake_models(monkeypatch):
    seen = []

    def infer(pairs, model):
        assert model == MODEL
        seen.append(pairs)
        return [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]

    backend = SimpleNamespace(verify_model=lambda digest: {"manifest_digest": digest, "model_id": "fake-only"}, infer_many=infer)
    monkeypatch.setattr(check, "_models", lambda: backend)
    monkeypatch.setattr(neural_models, "model_catalog", lambda: {"available": True, "embedding": {"manifest_digest": "e" * 64}})
    monkeypatch.setattr(neural_models, "embed_texts", lambda texts: [[1.0, 0.0], [1.0, 0.0]])
    return backend, seen


def evaluate(**kwargs):
    return check.evaluate(
        kwargs.pop("answer", ANSWER), kwargs.pop("citations", [source()]), kwargs.pop("query", QUERY), model_digest=MODEL, **kwargs
    )


def test_exact_adjacent_span_not_rewritten_and_complete_candidates(fake_models):
    result = evaluate()
    assert result["passed"] and result["schema"] == "local-rag-faithfulness-evaluation-v2"
    assert result["policy_version"] == "cited-claims-nli-v2"
    spans = result["source_premises"]
    for span in spans:
        assert "text" not in span and "scope_subject" not in span
        assert span["text_sha256"] == sha256(TEXT[span["start"] : span["end"]].encode()).hexdigest()
    structured = [p for p in spans if p["kind"] == "adjacent-header-duration-fact-v2"]
    assert len(structured) == 1
    assert TEXT[structured[0]["start"] : structured[0]["end"]] == "公开合成资料｜澄湾站点\n复核等待期：23天。\n"
    edge = result["claims"][0]["evidence"][0]
    assert len(edge["candidates"]) == len(spans) == len(result["pair_evidence"])
    assert len({p["pair_id"] for p in result["pair_evidence"]}) == len(spans)
    assert sum(c["selected"] for c in edge["candidates"]) == 1
    assert edge["candidate_id"] == structured[0]["candidate_id"]
    assert all(p["probabilities"] for p in result["pair_evidence"])
    assert result["pair_budget"]["model_output_complete"]


@pytest.mark.parametrize("query", [QUERY, "澄湾站点复核等待期是几天？", "澄湾站点复核等待期多久？", "澄湾站点复核等待期多长？"])
def test_duration_phrases_explicitly_recognized(fake_models, query):
    assert evaluate(query=query)["passed"]


def test_v1_unchanged_and_v2_explicit_only(fake_models):
    assert v1._question_target(QUERY, ANSWER) == ("unsupported", False)
    assert check._question_target(QUERY, ANSWER) == ("duration", True)
    with pytest.raises(ValueError):
        check.policy(MODEL, "cited-claims-nli-v1")
    assert check.policy(MODEL)["thresholds"] == {
        "entailment_min": 0.8,
        "contradiction_max": 0.1,
        "contradiction_min": 0.5,
        "semantic_relevance_cosine_min": 0.35,
    }


@pytest.mark.parametrize(
    "scores",
    [
        {"entailment": 0.79, "neutral": 0.20, "contradiction": 0.01},
        {"entailment": 0.80, "neutral": 0.09, "contradiction": 0.11},
        {"entailment": 0.01, "neutral": 0.04, "contradiction": 0.95},
    ],
)
def test_literal_correctness_never_replaces_actual_nli_threshold(fake_models, scores):
    backend, _ = fake_models
    backend.infer_many = lambda pairs, model: [scores for _ in pairs]
    result = evaluate()
    assert not result["passed"]
    assert all(p["probabilities"] == scores for p in result["pair_evidence"])


@pytest.mark.parametrize(
    "mutate",
    [
        lambda rows: rows[:-1],
        lambda rows: rows + rows[:1],
        lambda rows: [{"entailment": float("nan"), "neutral": 0.0, "contradiction": 0.0}] * len(rows),
        lambda rows: [{"entailment": 0.9, "neutral": 0.9, "contradiction": 0.0}] * len(rows),
    ],
)
def test_invalid_or_missing_model_output_entire_batch_unknown(fake_models, mutate):
    backend, _ = fake_models
    backend.infer_many = lambda pairs, model: mutate([{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs])
    result = evaluate()
    assert not result["passed"] and not result["pair_budget"]["model_output_complete"]
    assert all(p["probabilities"] is None for p in result["pair_evidence"])


@pytest.mark.parametrize(
    "text,answer,query",
    [
        (TEXT, ANSWER.replace("23", "24"), QUERY),
        (TEXT, ANSWER.replace("澄湾", "松澜"), QUERY),
        (TEXT, ANSWER, QUERY.replace("澄湾", "松澜")),
        (TEXT.replace("23天", "不允许复核23天"), ANSWER, QUERY),
        (TEXT.replace("23天", "23个月"), ANSWER, QUERY),
        (TEXT + "主题：松澜站点\n复核等待期：23天。\n", ANSWER, QUERY),
        (TEXT.replace("复核等待期：23天。", "复核等待期：23天。\n复核等待期：24天。"), ANSWER, QUERY),
        (TEXT, ANSWER, QUERY + "费用是多少？"),
    ],
)
def test_false_claim_scope_conflict_polarity_and_multiple_targets_cannot_pass_high_fake_nli(fake_models, text, answer, query):
    assert not evaluate(answer=answer, query=query, citations=[source(text)])["passed"]


def test_title_and_fact_cannot_join_across_chunks(fake_models):
    result = evaluate(citations=[source("公开合成资料｜澄湾站点\n"), source("复核等待期：23天。\n")])
    assert not result["passed"]
    assert not any(p["kind"] == "adjacent-header-duration-fact-v2" for p in result["source_premises"])


def test_premise_budget_does_not_pick_only_supporting_span(fake_models):
    result = evaluate(citations=[source(TEXT + "背景。" * 8)])
    assert result["status"] == "unknown" and not result["passed"]
    assert result["reason_codes"] == ["SOURCE_PREMISES_OUTSIDE_BOUND"]
    assert not fake_models[1]


def test_bidirectional_reference_retains_all_candidates(fake_models):
    result = evaluate(expected_answer=ANSWER)
    assert result["passed"]
    assert len(result["semantic_reference"]["directions"]) == 2
    assert all(item["candidates"] for item in result["semantic_reference"]["directions"])


def test_formal_evidence_is_hash_only_but_source_spans_reconstruct_exact_crlf(fake_models):
    import json

    raw = TEXT.replace("\n", "\r\n")
    result = evaluate(citations=[source(raw)])
    assert result["passed"]
    for span in result["source_premises"]:
        assert span["text_sha256"] == sha256(raw[span["start"] : span["end"]].encode()).hexdigest()
    serialized = json.dumps(result, ensure_ascii=False)
    assert "澄湾" not in serialized and "23天" not in serialized
    assert all("premise_text" not in p and "hypothesis_text" not in p for p in result["pair_evidence"])
    edges = result["claims"][0]["evidence"]
    ids = {p["pair_id"] for p in result["pair_evidence"]}
    assert all(c["pair_id"] in ids for e in edges for c in e["candidates"])


def test_pair_budget_overflow_is_unknown_before_any_nli_without_cherry_picking(fake_models):
    sources = [source(TEXT.replace("23天", f"{n}天")) for n in (23, 24, 25)]
    answer = "".join(f"澄湾站点的复核等待期是{n}天[1][2][3]。" for n in range(21, 27))
    result = evaluate(answer=answer, citations=sources)
    assert result["status"] == "unknown" and not result["passed"]
    assert result["reason_codes"] == ["PAIR_BUDGET_EXCEEDED"]
    assert result["pair_budget"]["requested"] > 48
    assert len(result["pair_evidence"]) == result["pair_budget"]["requested"]
    assert not fake_models[1]


def test_missing_batch_and_complex_structured_fact_never_pass(fake_models):
    fake_models[0].infer_many = lambda pairs, model: None
    assert not evaluate()["passed"]
    fake_models[0].infer_many = lambda pairs, model: [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} for _ in pairs]
    result = evaluate(citations=[source(TEXT.replace("23天。", "23天，特殊情况下24天。"))])
    assert not result["passed"]
    assert "STRUCTURED_FACT_COMPLEX_REQUIRES_REVIEW" in result["reason_codes"]


def test_r2_appends_exact_subject_span_preserving_all_revision1_candidates(fake_models, monkeypatch):
    from runtime.rag import faithfulness_v2 as original

    previous, _ = original.source_premises(source(), 1)
    current, _ = check.source_premises(source(), 1)
    assert current[: len(previous)] == previous
    assert len(current) == len(previous) + 1
    extra = current[-1]
    assert extra["kind"] == "adjacent-subject-duration-fact-v2-r2"
    assert extra["text"] == TEXT[extra["start"] : extra["end"]] == "澄湾站点\n复核等待期：23天。\n"
    monkeypatch.setattr(original, "_models", lambda: fake_models[0])
    assert check.policy(MODEL)["policy_revision"] == 2
    assert check.policy(MODEL)["policy_digest"] != original.policy(MODEL)["policy_digest"]
    assert evaluate()["policy_revision"] == 2


def test_extra_candidate_requires_its_own_unchanged_model_threshold(fake_models):
    backend, _ = fake_models

    def infer(pairs, model):
        return [
            {"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01}
            if premise.startswith("澄湾站点\n")
            else {"entailment": 0.78501041, "neutral": 0.01660779, "contradiction": 0.1983818}
            for premise, _ in pairs
        ]

    backend.infer_many = infer
    result = evaluate()
    assert result["passed"]
    selected = result["claims"][0]["evidence"][0]["candidate_id"]
    assert next(p for p in result["source_premises"] if p["candidate_id"] == selected)["kind"] == "adjacent-subject-duration-fact-v2-r2"
    assert any(p["probabilities"]["entailment"] == 0.78501041 for p in result["pair_evidence"])
    backend.infer_many = lambda pairs, model: [{"entailment": 0.78501041, "neutral": 0.01660779, "contradiction": 0.1983818} for _ in pairs]
    assert not evaluate()["passed"]


@pytest.mark.parametrize("prefix", ["主题：", "标题:", "公开合成资料｜"])
def test_recognized_pure_label_prefix_only_removed_by_original_contiguous_start(fake_models, prefix):
    raw = TEXT.replace("公开合成资料｜", prefix).replace("\n", "\r\n")
    rows, _ = check.source_premises(source(raw), 1)
    extra = rows[-1]
    assert extra["text"] == raw[extra["start"] : extra["end"]] == "澄湾站点\r\n复核等待期：23天。\r\n"
    assert evaluate(citations=[source(raw)])["passed"]


def test_no_arbitrary_prefix_removal_or_skipping_nonadjacent_line(fake_models):
    for raw in [TEXT.replace("公开合成资料｜", "不保证真实｜"), TEXT.replace("站点\n", "站点\n背景说明\n")]:
        rows, _ = check.source_premises(source(raw), 1)
        assert not any(p["kind"] == "adjacent-subject-duration-fact-v2-r2" for p in rows)
        assert not evaluate(citations=[source(raw)])["passed"]
