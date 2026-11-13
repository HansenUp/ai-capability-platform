"""Real offline pretrained inference plus independent provenance rejection checks.

The signed source fixture creates only test document data; these HTTP/backend
checks are not a substitute for the product's real UI acceptance.
"""

from __future__ import annotations

import copy
import os
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from test_r2_rag_retrieval import source  # noqa: F401 -- signed identity fixture

from runtime.main import app
from runtime.quality.common import digest
from runtime.rag import neural_index, neural_models, retrieval
from runtime.rag.models import RagChunk, RagDocument
from runtime.state import db


@pytest.fixture
async def actual(source, monkeypatch):  # noqa: F811 -- pytest fixture injection
    monkeypatch.setenv("RUNTIME_RAG_NEURAL", "1")
    if not neural_models.model_catalog()["available"]:
        if os.environ.get("RUNTIME_RAG_REQUIRE_MODELS") == "1":
            pytest.fail("required actual pretrained models unavailable")
        pytest.skip("optional local pretrained weights are not installed")
    row, principal, config, provider = source
    async with db.SessionLocal() as session:
        document = await session.get(RagDocument, row.document_id)
        chunks = list(
            (await session.scalars(select(RagChunk).where(RagChunk.document_id == row.document_id).order_by(RagChunk.ordinal))).all()
        )
        index = neural_index.build_index(document, chunks)
        document.neural_index, document.neural_digest = index, digest(index)
        await session.commit()
    return row, principal, config, provider, index


@pytest.mark.parametrize("mode,rerank", [("vector", False), ("hybrid", False), ("hybrid", True)])
async def test_actual_pretrained_pipeline_binds_model_index_and_stages(actual, mode, rerank):
    row, principal, config, _, index = actual
    async with db.SessionLocal() as session:
        document = await session.get(RagDocument, row.document_id)
        reference = {
            **config["synthetic_rag"],
            "search": {"mode": mode, "rerank": rerank, "vector_index_digest": document.neural_digest, "neural": index["models"]},
        }
    result = await retrieval.retrieve({**config, "synthetic_rag": reference}, "发票报销审批期限", principal)
    payload = result.payload()
    assert payload["schema"] == "local-pretrained-rag-v3"
    assert payload["pipeline"]["model_manifests"]["embedding"]["dimensions"] == 384
    assert payload["stages"]["vector"]
    assert bool(payload["stages"]["bm25"]) == (mode == "hybrid")
    assert bool(payload["stages"]["rerank"]) == rerank
    assert result.citations[0]["ordinal"] == 0
    assert payload == (await retrieval.retrieve({**config, "synthetic_rag": reference}, "发票报销审批期限", principal)).payload()
    async with db.SessionLocal() as session:
        document = await session.get(RagDocument, row.document_id)
        bad = copy.deepcopy(document.neural_index)
        bad["chunks"][0]["vector"][0] += 0.25
        document.neural_index, document.neural_digest = bad, digest(bad)
        await session.commit()
    with pytest.raises(retrieval.RagError, match="integrity"):
        await retrieval.retrieve({**config, "synthetic_rag": reference}, "发票报销审批期限", principal)


async def test_http_build_is_explicit_owner_scoped_idempotent_and_model_bound(source, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RUNTIME_RAG_NEURAL", "1")
    if not neural_models.model_catalog()["available"]:
        if os.environ.get("RUNTIME_RAG_REQUIRE_MODELS") == "1":
            pytest.fail("required actual pretrained models unavailable")
        pytest.skip("optional local pretrained weights are not installed")
    row, principal, _, provider = source
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://runtime.test") as client:
        headers = {"Authorization": "Bearer " + principal.token}
        endpoint = f"/v1/rag/documents/{row.document_id}/neural-index"
        other = provider.token({"sub": "bob", "tenant": principal.tenant_id})
        assert (await client.post(endpoint, headers={"Authorization": "Bearer " + other})).status_code == 404
        built = await client.post(endpoint, headers=headers)
        assert built.status_code == 200, built.text
        body = built.json()
        assert body["neural_index_digest"] and body["embedding_manifest_digest"] and body["reranker_manifest_digest"]
        repeated = await client.post(endpoint, headers=headers)
        assert repeated.json() == body
        models = (await client.get("/v1/rag/models", headers=headers)).json()
        assert models["available"] is True
        assert models["embedding"]["manifest_digest"] == body["embedding_manifest_digest"]


def test_negative_cross_encoder_logits_are_kept_in_rank_order():
    rows = neural_index._ordered([{"chunk_id": "a:0", "ordinal": 0, "score": -5.1}, {"chunk_id": "a:1", "ordinal": 1, "score": -1.2}])
    assert [row["ordinal"] for row in rows] == [1, 0]
    assert [row["score"] for row in rows] == [-1.2, -5.1]


def test_explicit_neural_null_or_mutable_model_reference_never_downgrades():
    base = {"document_id": str(uuid4()), "version": "1", "sha256": "a" * 64, "top_k": 1}
    for neural in [None, {}, {"embedding_digest": "latest", "reranker_digest": "b" * 64}]:
        with pytest.raises(retrieval.RagError):
            retrieval.config_of(
                {"synthetic_rag": {**base, "search": {"mode": "hybrid", "rerank": True, "vector_index_digest": "c" * 64, "neural": neural}}}
            )
    old = retrieval.config_of({"synthetic_rag": {**base, "search": {"mode": "hybrid", "rerank": True, "vector_index_digest": "c" * 64}}})
    assert "neural" not in old.search.model_dump()
