"""Real signed source ACL/integrity; mocked neural check is not model evidence."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import select

from runtime.api import builder_rag_profiles
from runtime.execution import builder_rag_profile as factory
from runtime.quality.common import digest
from runtime.rag.models import RagChunk, RagDocument
from runtime.state import db
from test_r2_rag_ingestion import headers, setup as setup, upload


@pytest.fixture
def ragsetup(setup):
    setup[0].app.include_router(builder_rag_profiles.router)
    return setup


def selection(document, mode="keyword"):
    return {"document_id": document["document_id"], "version": document["version"], "sha256": document["sha256"], "mode": mode}


def test_signed_metadata_and_keyword_factory_are_read_only_and_no_store(ragsetup, monkeypatch):
    http, _, tenant = ragsetup
    doc = upload(ragsetup, content="只供索引的合成秘密原文，不能回传在模板目录中。")[0].json()
    def forbidden(*args):
        raise AssertionError("keyword must not touch neural/generation models")
    monkeypatch.setattr(factory, "neural_reference", forbidden)
    listed = http.get("/v1/builder/rag/documents", headers=headers(ragsetup))
    assert listed.status_code == 200
    assert listed.headers["cache-control"] == "no-store"
    assert len(listed.json()["items"]) == 1
    assert not any(key in listed.text for key in ("秘密原文", '"content"', '"text"', '"subjects"', '"owner"'))
    response = http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(doc))
    assert response.status_code == 200, response.text
    value = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert value["profile"]["profile_id"] == "local-synthetic-keyword-v1"
    assert value["profile"]["config"] == {"data_class": "public", "tools": [], "synthetic_rag": {
        "document_id": doc["document_id"], "version": "1", "sha256": doc["sha256"], "top_k": 3}}
    assert value["evidence"]["tenant_id"] == tenant
    assert value["selection_is_authorization"] is False
    assert value["evidence"]["executes_actions"] is False


def test_current_identity_acl_tenant_revocation_and_bad_pin_fail_closed(ragsetup, monkeypatch):
    http, _, _ = ragsetup
    doc = upload(ragsetup)[0].json()
    calls = []
    monkeypatch.setattr(factory, "neural_reference", lambda *args: calls.append(True))
    for who in (headers(ragsetup, "bob"), headers(ragsetup, tenant="other")):
        assert http.get("/v1/builder/rag/documents", headers=who).json()["items"] == []
        assert http.post("/v1/builder/rag/profiles", headers=who, json=selection(doc, "neural_generation")).status_code == 404
    assert calls == []
    assert http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json={**selection(doc), "sha256": "0" * 64}).status_code == 409
    assert http.put(f'/v1/rag/documents/{doc["document_id"]}/access', headers=headers(ragsetup), json={"active": False}).status_code == 200
    assert http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(doc)).status_code == 404
    unsigned = http.get("/v1/builder/rag/documents")
    assert unsigned.status_code == 401
    assert unsigned.headers["cache-control"] == "no-store"


def test_catalog_bounded_and_neural_missing_never_falls_back(ragsetup):
    http, _, _ = ragsetup
    for _ in range(6):
        doc = upload(ragsetup)[0].json()
    assert len(http.get("/v1/builder/rag/documents", headers=headers(ragsetup)).json()["items"]) == 5
    assert http.get("/v1/builder/rag/documents?limit=6", headers=headers(ragsetup)).status_code == 422
    response = http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(doc, "neural_generation"))
    assert response.status_code == 503, response.text
    assert response.json()["detail"]["code"] == "RAG_NEURAL_INDEX_UNAVAILABLE"
    assert "profile" not in response.json()
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("update", [{"mode": "vector"}, {"version": "2"}, {"document_id": "not-uuid"},
                                   {"mode": True}, {"extra": "data"}, {"sha256": "invalid"}])
def test_selection_is_strict(ragsetup, update):
    http, _, _ = ragsetup
    doc = upload(ragsetup)[0].json()
    response = http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json={**selection(doc), **update})
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.anyio
async def test_tampered_source_or_machine_filename_not_advertised(ragsetup):
    http, _, _ = ragsetup
    doc = upload(ragsetup)[0].json()
    async with db.SessionLocal() as session:
        chunk = await session.scalar(select(RagChunk).where(RagChunk.document_id == doc["document_id"]))
        chunk.text = "tampered"
        await session.commit()
    listed = http.get("/v1/builder/rag/documents", headers=headers(ragsetup)).json()
    assert listed["items"] == [] and listed["unavailable_count"] == 1
    assert http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(doc)).status_code == 409
    other = upload(ragsetup)[0].json()
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, other["document_id"])
        row.filename = "/private/machine/file.txt"
        await session.commit()
    response = http.get("/v1/builder/rag/documents", headers=headers(ragsetup))
    assert "/private" not in response.text
    assert http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(other)).status_code == 409


def test_neural_template_preserves_explicit_pins_and_rechecks_acl(ragsetup, monkeypatch):
    http, _, _ = ragsetup
    doc = upload(ragsetup)[0].json()
    def verified(document, chunks, reference):
        # Contract mock only; the parent will verify actual locked artifacts/index.
        return {**deepcopy(reference), "search": {"mode": "hybrid", "rerank": True, "vector_index_digest": "a" * 64,
            "neural": {"embedding_digest": "b" * 64, "reranker_digest": "c" * 64}},
            "generation": {"model_digest": "d" * 64, "evaluation": {"model_digest": "e" * 64, "policy_version": "cited-claims-nli-v1"}}}, "f" * 64
    monkeypatch.setattr(factory, "neural_reference", verified)
    original = factory.ingestion.authorized_document
    count = 0
    async def revoked(*args, **kwargs):
        nonlocal count
        count += 1
        if count == 2:
            raise HTTPException(404, "RAG document unavailable")
        return await original(*args, **kwargs)
    monkeypatch.setattr(factory.ingestion, "authorized_document", revoked)
    response = http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(doc, "neural_generation"))
    assert response.status_code == 404
    assert count == 2


@pytest.mark.anyio
async def test_neural_success_contract_uses_exact_reference_and_policy_evidence(ragsetup, monkeypatch):
    http, _, _ = ragsetup
    doc = upload(ragsetup)[0].json()
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, doc["document_id"])
        row.neural_index = {"models": {"embedding_digest": "b" * 64, "reranker_digest": "c" * 64}}
        row.neural_digest = digest(row.neural_index)
        await session.commit()
    def verified(document, chunks, reference):
        # Deliberate contract fixture, not an actual embedding/generation proof.
        return {**reference, "search": {"mode": "hybrid", "rerank": True, "vector_index_digest": document.neural_digest,
                "neural": {"embedding_digest": "b" * 64, "reranker_digest": "c" * 64}},
                "generation": {"model_digest": "d" * 64, "evaluation": {"model_digest": "e" * 64,
                "policy_version": "cited-claims-nli-v1"}}}, "f" * 64
    monkeypatch.setattr(factory, "neural_reference", verified)
    response = http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(doc, "neural_generation"))
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["profile"]["profile_id"] == "local-neural-generation-v1"
    assert value["profile"]["config"]["synthetic_rag"]["search"]["neural"]["embedding_digest"] == "b" * 64
    assert value["profile"]["config"]["synthetic_rag"]["generation"]["evaluation"]["model_digest"] == "e" * 64
    assert value["evidence"]["checks"]["evaluation_policy_digest"] == "f" * 64


@pytest.mark.anyio
async def test_malformed_neural_metadata_is_not_leaked_or_treated_as_indexed(ragsetup):
    http, _, _ = ragsetup
    doc = upload(ragsetup)[0].json()
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, doc["document_id"])
        row.neural_index = ["not-an-index", "/private/machine/path"]
        row.neural_digest = "a" * 64
        await session.commit()
    response = http.get("/v1/builder/rag/documents", headers=headers(ragsetup))
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert "/private" not in response.text


@pytest.mark.parametrize("missing", ["generation", "evaluation"])
def test_neural_reference_missing_locked_model_has_no_keyword_substitution(monkeypatch, missing):
    from runtime.rag import generative_model, neural_index, semantic_models
    from runtime.rag.retrieval import RagError
    monkeypatch.setattr(neural_index, "catalog", lambda: {"available": True,
        "embedding": {"manifest_digest": "b" * 64}, "reranker": {"manifest_digest": "c" * 64}})
    monkeypatch.setattr(neural_index, "verify_index", lambda *args: {})
    monkeypatch.setattr(generative_model, "model_catalog", lambda: {"available": missing != "generation", "manifest_digest": "d" * 64})
    monkeypatch.setattr(semantic_models, "model_catalog", lambda: {"available": missing != "evaluation", "manifest_digest": "e" * 64})
    document = SimpleNamespace(neural_index={"models": {}}, neural_digest="a" * 64)
    reference = {"document_id": str(uuid4()), "version": "1", "sha256": "f" * 64, "top_k": 3}
    with pytest.raises(RagError, match="artifacts/dependencies"):
        factory.neural_reference(document, [], reference)


@pytest.mark.parametrize("revocation", ["active", "subjects"])
def test_refresh_inside_authorized_helper_cannot_return_revoked_metadata_or_template(ragsetup, monkeypatch, revocation):
    http, _, _ = ragsetup
    doc = upload(ragsetup)[0].json()
    original = factory.ingestion.authorized_document
    async def refreshed(*args, **kwargs):
        row = await original(*args, **kwargs)
        if revocation == "active":
            row.active = False
        else:
            row.subjects, row.groups, row.roles = [], [], []
        return row
    monkeypatch.setattr(factory.ingestion, "authorized_document", refreshed)
    listed = http.get("/v1/builder/rag/documents", headers=headers(ragsetup))
    assert listed.status_code == 200 and listed.json()["items"] == []
    response = http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(doc))
    assert response.status_code == 404
