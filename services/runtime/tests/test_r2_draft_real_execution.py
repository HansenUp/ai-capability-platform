"""Real driver uses immutable Console draft snapshots without publication."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP

from runtime import draft_execution
from runtime.api import auth, workbench
from runtime.api.auth import Principal
from runtime.quality import common
from runtime.state import db


@pytest.fixture
def owner(client, monkeypatch):
    provider = IdP()
    tenant = "draft-real-" + uuid4().hex[:12]
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    monkeypatch.setattr(
        auth,
        "settings",
        replace(auth.settings, runtime_env="dev", auth_required=True, jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE),
    )
    auth.set_transport_for_tests(provider.transport())
    token = provider.token({"sub": "alice", "tenant": tenant})
    principal = Principal(subject="human:alice", tenant_id=tenant, auth_method="user", token=token)
    yield principal
    auth.set_transport_for_tests(None)


async def seed(owner: Principal, config: dict[str, Any] | None = None) -> db.DebugAttempt:
    snapshot = {
        "agent_id": "draft-only-" + uuid4().hex[:12],
        "version": "unpublished-1",
        "system_prompt": "Only local synthetic input",
        "model_alias": "mock",
        "harness": "mock",
        "config": {"tools": [], **(config or {})},
    }
    row = db.DebugAttempt(
        attempt_id=str(uuid4()),
        debug_id="debug_" + uuid4().hex[:24],
        scope_id=workbench.user_scope(owner),
        tenant_id=owner.tenant_id,
        subject=owner.subject,
        source_agent=snapshot["agent_id"],
        source_version=snapshot["version"],
        snapshot=snapshot,
        snapshot_digest=common.digest({k: snapshot[k] for k in ("system_prompt", "model_alias", "harness", "config")}),
        input_text="Synthetic draft greeting",
        fingerprint="f" * 64,
        status="EXECUTING",
        revision=2,
        acknowledged=False,
        result={"execution_mode": "local_real"},
        execution_started_at=datetime.now(UTC),
    )
    async with db.SessionLocal() as session:
        session.add(db.WorkbenchScope(scope_id=row.scope_id, active_attempt=row.attempt_id, revision=1))
        session.add(row)
        await session.commit()
    return row


def test_real_driver_no_published_or_hidden_agent_created(owner):
    async def run():
        row = await seed(owner)
        result = await draft_execution.execute(row, owner)
        assert result["run_state"] == "completed" and result["execution_mode"] == "local_real"
        assert result["formal_run"] is False and result["text"]
        async with db.SessionLocal() as session:
            assert await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == row.source_agent)) is None
            stored = await session.get(db.Run, result["run_id"])
            assert stored.durable is False
            restored = await draft_execution.load_for_run(stored, owner)
            assert restored.agent_id == row.source_agent and restored.status == "draft" and restored.rollout_percent == 0
            assert common.config_digest(restored) == row.snapshot_digest
            initial = await session.get(db.RunInput, result["run_id"])
            assert initial.messages == [{"role": "user", "content": row.input_text}]
        with pytest.raises(HTTPException) as error:
            await draft_execution.execute(row, owner)
        assert error.value.status_code == 409
        async with db.SessionLocal() as session:
            assert len((await session.scalars(select(db.Run).where(db.Run.agent_id == row.source_agent))).all()) == 1

    asyncio.run(run())


@pytest.mark.parametrize("change", ["snapshot", "run_id", "subject", "tenant", "created_binding", "created_agent", "rollout"])
def test_isolated_loader_never_falls_back_on_corruption(owner, change):
    async def run():
        row = await seed(owner)
        result = await draft_execution.execute(row, owner)
        async with db.SessionLocal() as session:
            stored = await session.get(db.Run, result["run_id"])
            attempt = await session.get(db.DebugAttempt, row.attempt_id)
            if change == "snapshot":
                attempt.snapshot = {**attempt.snapshot, "system_prompt": "tampered"}
            elif change == "run_id":
                attempt.result = {**attempt.result, "run_id": "run_other"}
            elif change in {"subject", "tenant"}:
                setattr(stored, "subject" if change == "subject" else "tenant_id", "other")
            else:
                event = await session.get(db.RunEventRow, {"run_id": stored.run_id, "seq": 1})
                field = {"created_binding": "quality_source", "created_agent": "agent_id", "rollout": "rollout"}[change]
                event.payload = {**event.payload, field: "bad"}
            await session.commit()
            with pytest.raises(HTTPException) as error:
                await draft_execution.load_for_run(stored, owner)
            assert error.value.status_code in {404, 409}

    asyncio.run(run())


def test_foreign_subject_cannot_restore_snapshot(owner):
    async def run():
        row = await seed(owner)
        result = await draft_execution.execute(row, owner)
        async with db.SessionLocal() as session:
            stored = await session.get(db.Run, result["run_id"])
            with pytest.raises(HTTPException) as error:
                await draft_execution.load_for_run(stored, replace(owner, subject="human:bob"))
            assert error.value.status_code == 404

    asyncio.run(run())


@pytest.mark.parametrize("config", [{"tools": ["mail.send"]}, {"tools": ["ticket.close_batch"]}, {"skills": ["x"]}, {"user_input": True}])
def test_unsupported_or_write_draft_rejected_before_run(owner, config):
    async def run():
        row = await seed(owner, config)
        with pytest.raises(HTTPException) as error:
            await draft_execution.execute(row, owner)
        assert error.value.status_code == 409
        async with db.SessionLocal() as session:
            assert await session.scalar(select(db.Run).where(db.Run.agent_id == row.source_agent)) is None

    asyncio.run(run())


def test_profile_disabled_and_stale_identity_rejected(owner, monkeypatch):
    async def run():
        row = await seed(owner)
        monkeypatch.delenv("RUNTIME_DRAFT_REAL")
        with pytest.raises(HTTPException) as error:
            await draft_execution.execute(row, owner)
        assert error.value.status_code == 503
        monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
        with pytest.raises(Exception) as error:
            await draft_execution.execute(row, replace(owner, token=uuid4().hex))
        assert "identity" in str(error.value).lower()

    asyncio.run(run())


def test_source_loader_rechecks_current_agent_acl(owner, monkeypatch):
    from runtime.api import agent_access

    async def run():
        row = await seed(owner)
        result = await draft_execution.execute(row, owner)

        async def denied(*_args):
            return False

        monkeypatch.setattr(agent_access, "allowed", denied)
        async with db.SessionLocal() as session:
            stored = await session.get(db.Run, result["run_id"])
            with pytest.raises(HTTPException) as error:
                await draft_execution.load_for_run(stored, owner)
            assert error.value.status_code == 404

    asyncio.run(run())


def test_real_read_only_tool_traverses_formal_gate(owner):
    async def run():
        row = await seed(owner, {"tools": ["ticket.get"]})
        async with db.SessionLocal() as session:
            attempt = await session.get(db.DebugAttempt, row.attempt_id)
            attempt.input_text = '!tool ticket.get {"id":"T-1001"}'
            await session.commit()
            row.input_text = attempt.input_text
        result = await draft_execution.execute(row, owner)
        async with db.SessionLocal() as session:
            records = (await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == result["run_id"]))).all()
            assert any(r.type == "tool.requested" for r in records)
            assert any(r.type in {"tool.result", "tool.denied"} for r in records)
        assert result["run_state"] in {"completed", "failed"}

    asyncio.run(run())


def test_unpublished_snapshot_actually_retrieves_and_checks_revocation(owner, monkeypatch):
    from runtime.rag import ingestion
    from runtime.rag.models import RagChunk, RagDocument
    from runtime.rag.retrieval import RagError

    monkeypatch.setenv("RUNTIME_SYNTHETIC_RAG", "1")

    async def run():
        ident = str(uuid4())
        content = "合成设备保修期为三年。"
        chunks = ingestion.chunk_text(content)
        document = RagDocument(
            document_id=ident,
            tenant_id=owner.tenant_id,
            owner=owner.subject,
            filename="draft-synthetic.txt",
            version="1",
            content=content,
            content_sha256=ingestion.sha(content),
            index_digest=ingestion.index_digest(content, chunks),
            parser_version=ingestion.PARSER_VERSION,
            active=True,
            subjects=[owner.subject],
            groups=[],
            roles=[],
            request_id=str(uuid4()),
            request_digest="a" * 64,
        )
        async with db.SessionLocal() as session:
            session.add(document)
            await session.flush()
            session.add_all([RagChunk(document_id=ident, chunk_id=f"{ident}:{chunk['ordinal']}", **chunk) for chunk in chunks])
            await session.commit()
        row = await seed(owner, {"synthetic_rag": {"document_id": ident, "version": "1", "sha256": document.index_digest, "top_k": 1}})
        async with db.SessionLocal() as session:
            attempt = await session.get(db.DebugAttempt, row.attempt_id)
            attempt.input_text = "设备保修期"
            row.input_text = attempt.input_text
            await session.commit()
        result = await draft_execution.execute(row, owner)
        assert result["run_state"] == "completed" and "三年" in result["text"]
        async with db.SessionLocal() as session:
            assert await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == row.source_agent)) is None
            doc = await session.get(RagDocument, ident)
            doc.active = False
            await session.commit()
            stored = await session.get(db.Run, result["run_id"])
            with pytest.raises(RagError):
                await draft_execution.load_for_run(stored, owner)

    asyncio.run(run())
