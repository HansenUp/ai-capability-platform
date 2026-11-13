"""Numeric cosine vectors, immutable persisted indexes and signed owner backfill."""

from __future__ import annotations

import math
from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_r2_rag_ingestion import headers, upload
from test_r2_rag_ingestion import setup as setup

from runtime.quality.common import digest
from runtime.rag import ingestion, vectors
from runtime.rag.models import RagDocument
from runtime.state import db


def indexed(content="合成汽车保修期限为三十个月。"):
    chunks = ingestion.chunk_text(content)
    source = ingestion.index_digest(content, chunks)
    index = vectors.build_index("document", "1", source, chunks)
    row = SimpleNamespace(document_id="document", version="1", index_digest=source, vector_index=index, vector_digest=digest(index))
    return row, chunks


def test_embeddings_are_deterministic_numeric_unit_vectors():
    a = vectors.embed("质保多久")
    assert len(a) == 256
    assert a == vectors.embed("质保多久")
    assert all(type(value) is float and math.isfinite(value) for value in a)
    assert sum(value * value for value in a) == pytest.approx(1, abs=1e-10)
    assert any(value < 0 for value in a)
    assert vectors.embed("") == [0.0] * 256


def test_disclosed_concepts_match_without_literal_keyword_overlap():
    chunks = [
        {"ordinal": 0, "sha256": ingestion.sha("保修期限三十个月"), "text": "保修期限三十个月"},
        {"ordinal": 1, "sha256": ingestion.sha("今天晴天"), "text": "今天晴天"},
    ]
    index = vectors.build_index("doc", "1", "a" * 64, chunks)
    ranked = vectors.rank(index, "质保多久")
    assert ranked[0]["ordinal"] == 0
    assert ranked[0]["score"] > 0.7
    assert vectors.concepts("质保多久") == {"warranty", "duration"}
    # The declared synonym vocabulary is part of the immutable index manifest.
    assert index["lexicon_digest"] == digest(vectors.CONCEPT_ALIASES)


def test_cosine_ranking_uses_vector_coordinates_and_stable_ties():
    unit = vectors.embed("car")
    index = {
        "chunks": [
            {"chunk_id": "b", "ordinal": 1, "vector": unit},
            {"chunk_id": "a", "ordinal": 0, "vector": unit},
            {"chunk_id": "opposite", "ordinal": 2, "vector": [-v for v in unit]},
        ]
    }
    ranked = vectors.rank(index, "car")
    assert [row["chunk_id"] for row in ranked] == ["a", "b"]
    assert ranked[0]["score"] == 1


@pytest.mark.parametrize("tamper", ["coordinate", "chunk_hash", "model", "dimensions", "lexicon", "boolean", "nan", "missing"])
def test_any_vector_manifest_or_value_tamper_is_rejected(tamper):
    row, chunks = indexed()
    index = deepcopy(row.vector_index)
    if tamper == "coordinate":
        index["chunks"][0]["vector"][0] += 0.01
    elif tamper == "chunk_hash":
        index["chunks"][0]["chunk_sha256"] = "0" * 64
    elif tamper == "model":
        index["embedding_model"] = "other"
    elif tamper == "dimensions":
        index["dimensions"] = 128
    elif tamper == "lexicon":
        index["lexicon_digest"] = "0" * 64
    elif tamper == "boolean":
        index["chunks"][0]["vector"][0] = True
    elif tamper == "nan":
        index["chunks"][0]["vector"][0] = float("nan")
    elif tamper == "missing":
        index["chunks"] = []
    row.vector_index = index
    # An attacker changing only the stored digest still cannot match recomputation.
    if tamper != "nan":
        row.vector_digest = digest(index)
    with pytest.raises(vectors.VectorIndexError):
        vectors.verify_index(row, chunks)


def test_missing_index_and_reference_digest_mismatch_fail_closed():
    row, chunks = indexed()
    with pytest.raises(vectors.VectorIndexError):
        vectors.verify_index(row, chunks, "f" * 64)
    row.vector_index = row.vector_digest = None
    with pytest.raises(vectors.VectorIndexError) as error:
        vectors.verify_index(row, chunks)
    assert error.value.code == "RAG_VECTOR_INDEX_UNAVAILABLE"


async def test_upload_persists_vectors_but_only_returns_safe_metadata(setup):
    http, _, _ = setup
    response, _ = upload(setup)
    assert response.status_code == 201, response.text
    meta = response.json()
    assert meta["embedding_model"] == vectors.MODEL
    assert meta["embedding_dimensions"] == 256
    assert "vector_index" not in meta
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, meta["document_id"])
        assert row is not None
        assert row.vector_digest == meta["vector_index_digest"]
        assert len(row.vector_index["chunks"]) == meta["chunk_count"]
        await vectors.verify_for_reference(session, row, meta["vector_index_digest"])
    # Same indexed object, no mutation or rebuild, for repeated explicit request.
    ensured = http.post("/v1/rag/documents/" + meta["document_id"] + "/vector-index", headers=headers(setup))
    assert ensured.status_code == 200 and ensured.json() == meta


async def test_legacy_explicit_backfill_is_owner_authorized_and_immutable(setup):
    http, _, _ = setup
    response, _ = upload(setup)
    meta = response.json()
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, meta["document_id"])
        row.vector_index = row.vector_digest = None
        row.subjects = ["human:alice", "human:bob"]
        await session.commit()
    url = "/v1/rag/documents/" + meta["document_id"] + "/vector-index"
    assert http.post(url, headers=headers(setup, "bob")).status_code == 404
    backfilled = http.post(url, headers=headers(setup))
    assert backfilled.status_code == 200, backfilled.text
    assert backfilled.json()["vector_index_digest"] == meta["vector_index_digest"]
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, meta["document_id"])
        corrupted = deepcopy(row.vector_index)
        corrupted["chunks"][0]["vector"][0] += 1
        row.vector_index = corrupted
        await session.commit()
    assert http.post(url, headers=headers(setup)).status_code == 409
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, meta["document_id"])
        assert row.vector_index == corrupted  # Never repairs/replaces an unknown immutable object.


async def test_vector_backfill_does_not_grant_revoked_owner_consumption(setup):
    http, _, _ = setup
    response, _ = upload(setup)
    document_id = response.json()["document_id"]
    url = "/v1/rag/documents/" + document_id
    assert http.put(url + "/access", headers=headers(setup), json={"active": False, "subjects": []}).status_code == 200
    assert http.post(url + "/vector-index", headers=headers(setup)).status_code == 404
