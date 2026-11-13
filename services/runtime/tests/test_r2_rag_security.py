"""Independent RAG security checks over persisted indexes and signed principals.

The synthetic Run fixture below is fault-injection data for read authorization,
not evidence that a business workflow executed.
"""

# ruff: noqa: F811 -- pytest fixture injection intentionally shadows imported fixture
from __future__ import annotations

import dataclasses
from uuid import uuid4

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from test_r2_rag_retrieval import source  # noqa: F401 -- real signed identity fixture

from ai_contract import RunEventType
from runtime.api import auth, messages
from runtime.rag import execution, retrieval
from runtime.rag.models import RagChunk, RagDocument
from runtime.state import db
from runtime.state.eventlog import EventLog


async def persisted_read_fixture(source):
    document, principal, config, _ = source
    agent_id = "security-" + uuid4().hex[:12]
    run_id = str(uuid4())
    result = await retrieval.retrieve(config, "报销", principal)
    async with db.SessionLocal() as session:
        session.add(
            db.AgentVersion(
                agent_id=agent_id,
                version="1",
                tenant_id=principal.tenant_id,
                harness="mock",
                model_alias="mock",
                system_prompt="",
                config=config,
                status="published",
            )
        )
        session.add(
            db.Run(
                run_id=run_id,
                tenant_id=principal.tenant_id,
                agent_id=agent_id,
                agent_version="1",
                model_alias="mock",
                subject=principal.subject,
                state="completed",
            )
        )
        await session.flush()
        log = EventLog(session)
        await log.append(run_id, RunEventType.RUN_CREATED, {"agent_id": agent_id, "agent_version": "1"})
        await log.append(run_id, RunEventType.RAG_RETRIEVED, result.payload())
        await log.append(run_id, RunEventType.MODEL_RESPONSE, {"text": result.answer})
        await session.commit()
    return document, principal, run_id


async def revoke(document):
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, document.document_id)
        row.subjects = []
        await session.commit()


def request():
    return Request({"type": "http", "headers": []})


async def test_completed_run_sources_recheck_current_document_acl(source):
    document, principal, run_id = await persisted_read_fixture(source)
    assert await messages.run_reader(run_id, request(), principal) == "full"
    await revoke(document)
    with pytest.raises(HTTPException) as error:
        await messages.run_reader(run_id, request(), principal)
    assert error.value.status_code == 404


async def test_run_admin_is_not_implicit_document_consumer(source):
    _, principal, run_id = await persisted_read_fixture(source)
    admin = dataclasses.replace(principal, subject="human:bob", roles=frozenset({"platform-admin"}))
    with pytest.raises(HTTPException) as error:
        await messages.run_reader(run_id, request(), admin)
    assert error.value.status_code == 404


async def test_run_content_read_rechecks_index_integrity(source):
    document, principal, run_id = await persisted_read_fixture(source)
    async with db.SessionLocal() as session:
        chunk = await session.get(RagChunk, document.document_id + ":0")
        chunk.text = "FORGED_PRIVATE_CONTENT"
        await session.commit()
    with pytest.raises(HTTPException) as error:
        await messages.run_reader(run_id, request(), principal)
    assert error.value.status_code == 404


async def test_closed_profile_rejects_old_run_content_read(source, monkeypatch):
    _, principal, run_id = await persisted_read_fixture(source)
    monkeypatch.delenv("RUNTIME_SYNTHETIC_RAG")
    with pytest.raises(HTTPException) as error:
        await messages.run_reader(run_id, request(), principal)
    assert error.value.status_code == 404


async def test_cross_tenant_admin_cannot_read_rag_run(source):
    _, principal, run_id = await persisted_read_fixture(source)
    admin = dataclasses.replace(principal, tenant_id="other", roles=frozenset({"platform-admin"}))
    with pytest.raises(HTTPException) as error:
        await messages.run_reader(run_id, request(), admin)
    assert error.value.status_code == 404


async def test_service_token_never_replaces_current_human_for_rag_execution(source):
    document, principal, config, provider = source
    agent = db.AgentVersion(
        agent_id="security-model", version="1", tenant_id=document.tenant_id, harness="mock", model_alias="mock", config=config
    )
    service = provider.token({"sub": "service", "tenant": document.tenant_id, "client_id": "worker", "grant_type": "client_credentials"})
    with pytest.raises(retrieval.RagError):
        await execution.prepare(agent, [{"role": "user", "content": "报销"}], service, principal.subject)


async def test_current_stream_revocation_blocks_already_loaded_next_content_frame(source):
    document, principal, run_id = await persisted_read_fixture(source)
    assert await messages.run_reader(run_id, request(), principal) == "full"
    stream = messages.tail_run(run_id, principal=principal)
    first = await anext(stream)
    assert first.type == RunEventType.RUN_CREATED
    await revoke(document)
    remaining = []
    try:
        remaining = [item async for item in stream]
    except HTTPException as error:
        assert error.status_code in {403, 404, 409}
    finally:
        await stream.aclose()
    assert not any(getattr(item, "type", None) in {RunEventType.RAG_RETRIEVED, RunEventType.MODEL_RESPONSE} for item in remaining)


async def test_current_stream_reverifies_expired_or_rejected_signed_identity(source, monkeypatch):
    _, principal, run_id = await persisted_read_fixture(source)
    stream = messages.tail_run(run_id, principal=principal)
    assert (await anext(stream)).type == RunEventType.RUN_CREATED

    async def expired(_token):
        raise HTTPException(401, "expired")

    monkeypatch.setattr(auth, "verify_jwt", expired)
    remaining = [item async for item in stream]
    assert not any(getattr(item, "type", None) in {RunEventType.RAG_RETRIEVED, RunEventType.MODEL_RESPONSE} for item in remaining)
    await stream.aclose()


async def test_signed_http_event_read_and_new_stream_reject_after_revocation(source, client):
    document, principal, run_id = await persisted_read_fixture(source)
    headers = {"Authorization": "Bearer " + principal.token}
    before = client.get(f"/v1/runs/{run_id}/events", headers=headers)
    assert before.status_code == 200
    assert any(event["type"] == "rag.retrieved" for event in before.json())
    await revoke(document)
    for suffix in ("events", "stream", "inspector"):
        after = client.get(f"/v1/runs/{run_id}/{suffix}", headers=headers)
        assert after.status_code == 404
        assert "rag.retrieved" not in after.text
