"""Independent numeric/lexical/fusion provenance and deterministic ranking checks."""

from __future__ import annotations

import copy
import math
from types import SimpleNamespace
from uuid import uuid4

import pytest

from runtime.quality.common import digest
from runtime.rag import ranking, retrieval, vectors


def document(texts):
    ident = str(uuid4())
    chunks = [
        SimpleNamespace(
            chunk_id=f"{ident}:{i}", ordinal=i, start=i * 512, end=i * 512 + len(text), text=text, sha256=retrieval.digest(text)
        )
        for i, text in enumerate(texts)
    ]
    row = SimpleNamespace(document_id=ident, version="1", index_digest="a" * 64, filename="synthetic.txt")
    row.vector_index = vectors.build_index(ident, "1", row.index_digest, chunks)
    row.vector_digest = digest(row.vector_index)
    return row, chunks


def reference(row, mode="hybrid", rerank=True, top_k=3):
    return retrieval.RagConfig(
        document_id=row.document_id,
        version="1",
        sha256=row.index_digest,
        top_k=top_k,
        search=retrieval.SearchConfig(mode=mode, vector_index_digest=row.vector_digest, rerank=rerank),
    )


def test_legacy_keyword_payload_and_result_are_unchanged():
    row, chunks = document(["保修期限三十个月", "合成报销审批"])
    ref = retrieval.RagConfig(document_id=row.document_id, version="1", sha256=row.index_digest, top_k=3)
    result = retrieval.search_document(row, chunks, ref, "保修期限")
    payload = result.payload()
    assert set(payload) == {
        "schema",
        "algorithm",
        "document_id",
        "version",
        "sha256",
        "query_sha256",
        "matched",
        "citations",
        "answer_sha256",
    }
    assert payload["schema"] == "local-synthetic-rag-v1"
    assert payload["algorithm"] == "unicode-keyword-overlap-v1"
    assert [item["ordinal"] for item in result.citations] == [0]
    assert result.answer == "根据本地合成文档：\n[1] 保修期限三十个月"


def test_bm25_matches_formula_with_frequency_and_length_normalization():
    row, chunks = document(["alpha alpha", "beta beta beta beta", "alpha gamma"])
    values = ranking.bm25(chunks, "alpha")
    idf = math.log(1 + (3 - 2 + 0.5) / (2 + 0.5))
    expected = idf * 2 * 2.2 / (2 + 1.2 * (0.25 + 0.75 * 2 / (8 / 3)))
    assert values[0]["score"] == round(expected, 12)
    assert values[0]["ordinal"] == 0
    assert [item["rank"] for item in values] == [1, 2]


def test_vector_recalls_disclosed_concept_with_no_word_overlap():
    row, chunks = document(["设备保修期限三十个月", "合成报销审批"])
    result = retrieval.search_document(row, chunks, reference(row, "vector", False), "质保多久")
    assert not retrieval.terms("质保多久").intersection(retrieval.terms(chunks[0].text))
    assert result.citations[0]["ordinal"] == 0
    stages = result.payload()["stages"]
    assert stages["vector"] and stages["bm25"] == stages["fusion"] == stages["rerank"] == []
    assert 0 < stages["vector"][0]["score"] <= 1


def test_hybrid_union_and_rrf_are_real_reciprocal_rank_scores():
    lexical = [{"chunk_id": "a", "ordinal": 0, "score": 5, "rank": 1}]
    vector = [{"chunk_id": "b", "ordinal": 1, "score": 0.9, "rank": 1}, {"chunk_id": "a", "ordinal": 0, "score": 0.4, "rank": 2}]
    result = ranking.fuse(lexical, vector)
    assert result[0]["chunk_id"] == "a"
    assert result[0]["score"] == round(1 / 61 + 1 / 62, 12)
    assert result[1]["score"] == round(1 / 61, 12)


def test_rerank_can_change_order_for_exact_phrase():
    _, chunks = document(["alpha x beta alpha x beta", "alpha beta " + "gamma " * 45])
    lexical = ranking.bm25(chunks, "alpha beta")
    assert lexical[0]["ordinal"] == 0  # Frequency + short document wins first-stage BM25.
    reranked = ranking.rerank(lexical, chunks, "alpha beta")
    assert reranked[0]["ordinal"] == 1  # Transparent exact-phrase signal changes the order.
    assert reranked[0]["score"] > reranked[1]["score"]


@pytest.mark.parametrize("mode", ["vector", "hybrid"])
@pytest.mark.parametrize("rerank", [False, True])
def test_stages_final_citations_and_digest_are_bound(mode, rerank):
    row, chunks = document(["质保多久：三十个月", "保修期限是二十个月", "发票报销说明"])
    ref = reference(row, mode, rerank, top_k=1)
    result = retrieval.search_document(row, chunks, ref, "质保多久")
    payload = result.payload()
    assert payload["schema"] == "local-synthetic-rag-search-v2"
    assert payload["search"] == ref.search.model_dump()
    descriptor = payload["pipeline"]
    assert payload["pipeline_digest"] == digest(descriptor)
    assert descriptor["vector"]["min_similarity"] == 0.05
    assert descriptor["vector"]["support_gate"] == "original-feature-intersection-v1"
    final = payload["stages"]["rerank" if rerank else "fusion" if mode == "hybrid" else "vector"]
    assert [item["chunk_id"] for item in result.citations] == [final[0]["chunk_id"]]
    for stage in payload["stages"].values():
        assert len(stage) <= 8
        assert all(set(item) == {"chunk_id", "ordinal", "score", "rank"} and math.isfinite(item["score"]) for item in stage)
    assert result.payload() == retrieval.search_document(row, chunks, ref, "质保多久").payload()


def test_unknown_query_does_not_turn_hash_collision_into_a_match():
    row, chunks = document(["保修期限三十个月", "退款审批三个工作日"])
    # Search enough disjoint words to encounter positive signed-hash collisions.
    collisions = [f"unrelated{i}" for i in range(300) if vectors.rank(row.vector_index, f"unrelated{i}")]
    assert collisions
    result = retrieval.search_document(row, chunks, reference(row), collisions[0])
    assert result.answer == retrieval.NO_MATCH
    assert not result.citations
    assert all(not stage for stage in result.payload()["stages"].values())


def test_candidate_pool_and_final_top_k_are_independently_bounded():
    row, chunks = document([f"保修期限 三十个月 合成编号 {i}" for i in range(20)])
    result = retrieval.search_document(row, chunks, reference(row), "保修期限")
    assert len(result.citations) == 3
    assert all(len(stage) <= 8 for stage in result.payload()["stages"].values())


@pytest.mark.parametrize("mutation", ["missing", "vector", "digest"])
def test_vector_damage_fails_closed(mutation):
    row, chunks = document(["保修期限三十个月"])
    ref = reference(row)
    if mutation == "missing":
        row.vector_index = row.vector_digest = None
    elif mutation == "vector":
        row.vector_index = copy.deepcopy(row.vector_index)
        row.vector_index["chunks"][0]["vector"][0] += 0.1
    else:
        row.vector_digest = "0" * 64
    with pytest.raises(retrieval.RagError) as error:
        retrieval.search_document(row, chunks, ref, "保修期限")
    assert error.value.code in {"RAG_VECTOR_INDEX_INVALID", "RAG_VECTOR_INDEX_UNAVAILABLE"}


@pytest.mark.parametrize(
    "bad",
    [
        {"mode": "neural", "vector_index_digest": "a" * 64, "rerank": True},
        {"mode": "hybrid", "vector_index_digest": "a" * 64, "rerank": 1},
        {"mode": "hybrid", "vector_index_digest": "a" * 64, "rerank": True, "k": 60},
    ],
)
def test_invalid_search_configuration_rejected(bad):
    with pytest.raises(retrieval.RagError):
        retrieval.config_of({"synthetic_rag": {"document_id": str(uuid4()), "version": "1", "sha256": "a" * 64, "top_k": 3, "search": bad}})


def test_explicit_null_search_is_not_silently_downgraded():
    body = {"document_id": str(uuid4()), "version": "1", "sha256": "a" * 64, "top_k": 3, "search": None}
    with pytest.raises(retrieval.RagError):
        retrieval.config_of({"synthetic_rag": body})
