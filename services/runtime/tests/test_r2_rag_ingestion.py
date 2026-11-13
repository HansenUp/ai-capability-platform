"""Real signed local upload, deterministic index, current ACL and integrity rejection."""

from __future__ import annotations

import dataclasses
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import auth, rag_documents
from runtime.rag.ingestion import chunk_text, index_digest
from runtime.rag.models import RagChunk, RagDocument
from runtime.state import db


@pytest.fixture
def setup(client, monkeypatch):
    provider = IdP()
    monkeypatch.setenv("RUNTIME_SYNTHETIC_RAG", "1")
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings, auth_required=True, runtime_env="dev", jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE
        ),
    )
    auth.set_transport_for_tests(provider.transport())
    app = FastAPI()
    app.include_router(rag_documents.router)
    tenant = "rag-" + uuid4().hex[:12]
    with TestClient(app) as http:
        yield http, provider, tenant
    auth.set_transport_for_tests(None)


def headers(setup, sub="alice", tenant=None):
    _, provider, default_tenant = setup
    return bearer(provider.token({"tenant": tenant or default_tenant, "sub": sub}))


def upload(setup, **updates):
    http, _, _ = setup
    body = {
        "request_id": str(uuid4()),
        "filename": "synthetic.txt",
        "content": "合成产品GW200：保修期为三年。" * 70,
        "synthetic": True,
        **updates,
    }
    response = http.post("/v1/rag/documents", headers=headers(setup), json=body)
    return response, body


def test_upload_index_and_idempotency(setup):
    http, _, _ = setup
    response, body = upload(setup)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["sha256"] == index_digest(body["content"], chunk_text(body["content"]))
    assert row["chunk_count"] > 1
    assert "content" not in row
    chunks = http.get("/v1/rag/documents/" + row["document_id"] + "/chunks", headers=headers(setup)).json()["items"]
    assert len(chunks) == row["chunk_count"]
    assert chunks[0]["text"] == body["content"][:512]
    assert chunks[1]["start"] == 448
    retry = http.post("/v1/rag/documents", headers=headers(setup), json=body)
    assert retry.json() == row
    conflict = http.post("/v1/rag/documents", headers=headers(setup), json={**body, "content": "different"})
    assert conflict.status_code == 409
    assert http.get("/v1/rag/documents/by-request/" + body["request_id"], headers=headers(setup)).json() == row
    assert http.get("/v1/rag/documents/" + row["document_id"], headers=headers(setup)).status_code == 200
    assert http.get("/v1/rag/documents", headers=headers(setup)).headers["cache-control"] == "no-store"


def test_current_acl_tenant_and_owner_control(setup):
    http, _, _ = setup
    response, _ = upload(setup)
    doc = response.json()["document_id"]
    path = "/v1/rag/documents/" + doc
    assert http.get(path, headers=headers(setup, "bob")).status_code == 404
    assert http.get(path, headers=headers(setup, tenant="other-tenant")).status_code == 404
    assert http.get("/v1/rag/documents", headers=headers(setup, "bob")).json()["items"] == []
    assert http.put(path + "/access", headers=headers(setup, "bob"), json={"subjects": ["human:bob"]}).status_code == 404
    assert http.put(path + "/access", headers=headers(setup), json={"subjects": ["human:alice", "human:bob"]}).status_code == 200
    assert http.get(path, headers=headers(setup, "bob")).status_code == 200
    assert http.put(path + "/access", headers=headers(setup), json={"active": False}).status_code == 200
    assert http.get(path, headers=headers(setup)).status_code == 404
    # Owner may repair ACL after explicitly revoking itself, without consuming content.
    assert http.put(path + "/access", headers=headers(setup), json={"subjects": ["human:alice"]}).status_code == 200
    assert http.get(path, headers=headers(setup)).status_code == 200


@pytest.mark.parametrize(
    "updates",
    [
        {"synthetic": False},
        {"synthetic": 1},
        {"filename": "../x.txt"},
        {"filename": "x.pdf"},
        {"content": " "},
        {"content": "a\x00b"},
        {"content": "中" * 23000},
    ],
)
def test_upload_rejects_unsupported_inputs(setup, updates):
    response, _ = upload(setup, **updates)
    assert response.status_code == 422


@pytest.mark.anyio
async def test_chunk_tampering_is_not_silently_reindexed(setup):
    http, _, _ = setup
    response, _ = upload(setup)
    doc = response.json()["document_id"]
    async with db.SessionLocal() as session:
        chunk = await session.scalar(select(RagChunk).where(RagChunk.document_id == doc))
        chunk.text = "tampered"
        await session.commit()
    assert http.get("/v1/rag/documents/" + doc, headers=headers(setup)).status_code == 409
    async with db.SessionLocal() as session:
        stored = await session.get(RagDocument, doc)
        assert stored.content != "tampered"


def test_profile_unavailable_and_unsigned_rejected(setup, monkeypatch):
    http, _, _ = setup
    assert http.get("/v1/rag/documents").status_code == 401
    monkeypatch.delenv("RUNTIME_SYNTHETIC_RAG")
    assert http.get("/v1/rag/documents", headers=headers(setup)).status_code == 503


def test_service_account_cannot_upload(setup):
    from test_auth import app_claims

    http, provider, tenant = setup
    response = http.post(
        "/v1/rag/documents",
        headers=bearer(provider.token(app_claims(tenant=tenant))),
        json={"request_id": str(uuid4()), "filename": "synthetic.txt", "content": "synthetic", "synthetic": True},
    )
    assert response.status_code in {401, 403}


@pytest.mark.anyio
@pytest.mark.parametrize("field", ["content", "index_digest", "content_sha256", "parser_version"])
async def test_document_integrity_is_checked_before_exposure(setup, field):
    http, _, _ = setup
    response, _ = upload(setup)
    doc = response.json()["document_id"]
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, doc)
        setattr(row, field, "tampered")
        await session.commit()
    assert http.get("/v1/rag/documents/" + doc + "/chunks", headers=headers(setup)).status_code == 409
