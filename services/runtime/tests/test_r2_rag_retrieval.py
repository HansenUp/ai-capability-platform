"""Deterministic ranking and real persisted ACL/integrity checks for synthetic RAG."""

from __future__ import annotations

import dataclasses
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP

from ai_contract import DoneEvent, TextEvent, UsageEvent
from runtime.api import auth
from runtime.rag import execution, ingestion, retrieval
from runtime.rag.models import RagChunk, RagDocument
from runtime.state import db


@pytest.fixture
async def source(monkeypatch, client):
    monkeypatch.setenv("RUNTIME_SYNTHETIC_RAG", "1")
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings, auth_required=True, runtime_env="dev", jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE
        ),
    )
    provider = IdP()
    auth.set_transport_for_tests(provider.transport())
    async with db.engine.begin() as conn:
        await conn.run_sync(lambda sync: db.Base.metadata.create_all(sync, tables=[RagDocument.__table__, RagChunk.__table__]))
    ident = str(uuid4())
    tenant = "rag-" + ident[:8]
    content = "合成报销流程：凭发票报销，审批期限三个工作日。\n" + "x" * 530 + "\n火星运输：飞船每周三出发。"
    chunks = ingestion.chunk_text(content)
    row = RagDocument(
        document_id=ident,
        tenant_id=tenant,
        owner="human:alice",
        filename="policy.txt",
        version="1",
        content=content,
        content_sha256=ingestion.sha(content),
        index_digest=ingestion.index_digest(content, chunks),
        parser_version=ingestion.PARSER_VERSION,
        active=True,
        subjects=["human:alice"],
        groups=[],
        roles=[],
        request_id=str(uuid4()),
        request_digest="0" * 64,
    )
    async with db.SessionLocal() as session:
        session.add(row)
        await session.flush()
        session.add_all([RagChunk(document_id=ident, chunk_id=f"{ident}:{c['ordinal']}", **c) for c in chunks])
        await session.commit()
    token = provider.token({"sub": "alice", "tenant": tenant})
    principal = dataclasses.replace(auth.principal_from_claims(await auth.verify_jwt(token)), token=token)
    config = {"tools": [], "synthetic_rag": {"document_id": ident, "version": "1", "sha256": row.index_digest, "top_k": 1}}
    yield row, principal, config, provider
    auth.set_transport_for_tests(None)


@pytest.mark.parametrize(
    "value", [None, {}, {"document_id": "../secret"}, {"document_id": str(uuid4()), "version": "1", "sha256": "a" * 64, "top_k": True}]
)
def test_invalid_configuration_fails_closed(value):
    with pytest.raises(retrieval.RagError, match="invalid"):
        retrieval.config_of({"synthetic_rag": value})
    assert retrieval.config_of({}) is None


async def test_query_ranks_chunks_and_answer_cites_actual_matching_text(source):
    row, principal, config, _ = source
    result = await retrieval.retrieve(config, "火星运输", principal)
    assert result.citations[0]["ordinal"] == 1
    assert "飞船每周三" in result.answer
    assert "三个工作日" not in result.answer
    assert result.citations[0]["chunk_sha256"] == ingestion.sha(result.citations[0]["text"])
    assert result.payload()["query_sha256"] == retrieval.digest("火星运输")
    assert result.payload()["answer_sha256"] == retrieval.digest(result.answer)
    assert result.payload()["sha256"] == row.index_digest
    assert result.payload()["schema"] == retrieval.SCHEMA
    assert result.context.count("飞船每周三") == 1
    assert result.payload() == (await retrieval.retrieve(config, "火星运输", principal)).payload()


async def test_no_match_has_no_fabricated_citation(source):
    _, principal, config, _ = source
    result = await retrieval.retrieve(config, "unfindable987", principal)
    assert result.answer == retrieval.NO_MATCH
    assert result.citations == [] and result.payload()["matched"] is False


@pytest.mark.parametrize("query", ["", " " * 3, "a" * 4001])
async def test_bounded_query(source, query):
    _, principal, config, _ = source
    with pytest.raises(retrieval.RagError):
        await retrieval.retrieve(config, query, principal)


async def test_acl_rechecked_after_success_and_cross_tenant_denied(source):
    row, principal, config, _ = source
    await retrieval.retrieve(config, "报销", principal)
    with pytest.raises(HTTPException) as cross:
        await retrieval.retrieve(config, "报销", dataclasses.replace(principal, tenant_id="other"))
    assert cross.value.status_code == 404
    async with db.SessionLocal() as session:
        stored = await session.get(RagDocument, row.document_id)
        stored.subjects = []
        await session.commit()
    with pytest.raises(HTTPException) as revoked:
        await retrieval.retrieve(config, "报销", principal)
    assert revoked.value.status_code == 404
    agent = db.AgentVersion(agent_id="test", version="1", tenant_id=row.tenant_id, harness="mock", config=config)
    with pytest.raises(retrieval.RagError, match="document unavailable"):
        await execution.prepare(agent, [{"role": "user", "content": "报销"}], principal.token, principal.subject)


async def test_chunk_tamper_and_frozen_digest_rejected(source):
    row, principal, config, _ = source
    bad = {**config, "synthetic_rag": {**config["synthetic_rag"], "sha256": "0" * 64}}
    with pytest.raises(HTTPException) as stale:
        await retrieval.retrieve(bad, "报销", principal)
    assert stale.value.status_code == 409
    async with db.SessionLocal() as session:
        stored = await session.get(RagChunk, f"{row.document_id}:0")
        stored.text = "forged content"
        await session.commit()
    with pytest.raises(HTTPException) as tampered:
        await retrieval.retrieve(config, "报销", principal)
    assert tampered.value.status_code == 409


async def test_prepare_reverifies_signed_identity_and_turn_has_zero_provider_usage(source):
    row, principal, config, provider = source
    agent = db.AgentVersion(agent_id="test", version="1", tenant_id=row.tenant_id, harness="mock", config=config)
    result = await execution.prepare(agent, [{"role": "user", "content": "报销"}], principal.token, principal.subject)
    assert result is not None
    events = [event async for event in execution.turn(result, "run")]
    assert isinstance(events[0], TextEvent) and events[0].delta == result.answer
    assert isinstance(events[1], UsageEvent) and events[1].input_tokens == events[1].output_tokens == events[1].cost == 0
    assert isinstance(events[2], DoneEvent)
    await execution.validate(agent, principal.token, principal.subject)
    for token, subject in [
        (None, principal.subject),
        (principal.token, "human:bob"),
        (provider.token({"sub": "alice", "tenant": row.tenant_id, "exp": int(time.time()) - 1}), principal.subject),
    ]:
        with pytest.raises(retrieval.RagError):
            await execution.prepare(agent, [{"role": "user", "content": "报销"}], token, subject)


@pytest.mark.parametrize("extra", [{"tools": ["echo"]}, {"hooks": {"x": 1}}, {"resource_mounts": [{}]}, {"data_class": "internal"}])
async def test_unsupported_context_not_silently_ignored(source, extra):
    row, _, config, _ = source
    agent = db.AgentVersion(agent_id="test", version="1", tenant_id=row.tenant_id, harness="mock", config={**config, **extra})
    with pytest.raises(retrieval.RagError):
        execution.validate_agent(agent)


def test_stable_ties_use_chunk_ordinal():
    ident = str(uuid4())
    ref = retrieval.RagConfig(document_id=ident, version="1", sha256="a" * 64, top_k=1)
    doc = SimpleNamespace(document_id=ident, version="1", index_digest="a" * 64, filename="test.txt")
    chunks = [SimpleNamespace(ordinal=i, text="match", sha256=ingestion.sha("match"), start=i, end=i + 5) for i in [2, 0, 1]]
    assert retrieval.search_document(doc, chunks, ref, "match").citations[0]["ordinal"] == 0
