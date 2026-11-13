"""Shared application service policy and caller-owned transaction behavior."""
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from console_api import db
from console_api.auth import Operator, Role
from console_api.draft_service import AgentDraft, save_draft


def operator(role=Role.ADMIN, *, tenant=None, user="shared-owner"):
    return Operator(user, tenant or "shared-" + uuid.uuid4().hex, role)


def draft(**changes):
    return AgentDraft(**(dict(agent_id="shared", version="1", system_prompt="Original", expected_revision=0,
                             config={"extension": {"nested": [True, None, "retained"]}}) | changes))


@pytest.mark.asyncio
async def test_external_session_flushes_actual_revision_without_commit_and_caller_can_rollback(c):
    op = operator()
    async with db.SessionLocal() as session:
        result = await save_draft(draft(), None, op, session=session)
        assert result["revision"] == 1 and result["status"] == "draft"
        assert session.in_transaction()
        await session.rollback()
    async with db.SessionLocal() as verify:
        for table in (db.Agent, db.AgentVersion, db.UserAgent, db.Audit):
            assert await verify.scalar(select(func.count()).select_from(table).where(table.tenant_id == op.tenant)) == 0


@pytest.mark.asyncio
async def test_caller_exception_rolls_back_receipt_and_draft_as_one_transaction(c):
    op = operator()
    with pytest.raises(RuntimeError, match="receipt storage failed"):
        async with db.SessionLocal.begin() as session:
            await save_draft(draft(), None, op, session=session)
            session.add(db.Audit(actor=op.user, tenant_id=op.tenant, action="builder.receipt", object="synthetic", detail={}))
            await session.flush()
            raise RuntimeError("receipt storage failed")
    async with db.SessionLocal() as verify:
        assert await verify.scalar(select(func.count()).select_from(db.AgentVersion).where(db.AgentVersion.tenant_id == op.tenant)) == 0
        assert await verify.scalar(select(func.count()).select_from(db.Audit).where(db.Audit.tenant_id == op.tenant)) == 0


@pytest.mark.asyncio
async def test_committed_shared_save_is_same_form_draft_with_audit_and_cas(c):
    op = operator()
    async with db.SessionLocal.begin() as session:
        first = await save_draft(draft(), None, op, session=session)
    async with db.SessionLocal.begin() as session:
        second = await save_draft(draft(expected_revision=first["revision"], system_prompt="Updated"), None, op, session=session)
    assert second["revision"] == 2 and second["config"] == first["config"]
    headers = {"X-Console-User": op.user, "X-Console-Tenant": op.tenant, "X-Console-Role": "ADMIN"}
    observed = c.get("/agents", headers=headers).json()
    assert observed == [second]
    stale = c.post("/agents", headers=headers, json=draft(expected_revision=1).model_dump())
    assert stale.status_code == 409
    async with db.SessionLocal() as session:
        audits = (await session.scalars(select(db.Audit).where(db.Audit.tenant_id == op.tenant))).all()
        assert len(audits) == 2
        assert all(a.detail["_resource"]["agent_id"] == "shared" for a in audits)


@pytest.mark.asyncio
async def test_direct_service_does_not_depend_on_http_role_guard(c):
    op = operator(Role.USER)
    with pytest.raises(HTTPException) as denied:
        await save_draft(draft(), None, op)
    assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_other_admin_cannot_reuse_owner_draft(c):
    op = operator()
    await save_draft(draft(), None, op)
    with pytest.raises(HTTPException) as denied:
        await save_draft(draft(expected_revision=1), None, operator(tenant=op.tenant, user="unassigned"))
    assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_resource_save_requires_terminal_request_before_db_write(c):
    with pytest.raises(HTTPException) as denied:
        await save_draft(draft(config={"resource_mounts": [{"resource_id": "private"}]}), None, operator())
    assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_self_managed_session_factory_commits_and_returns_actual_defaults(c):
    op = operator()
    result = await save_draft(draft(), None, op, session_factory=db.SessionLocal)
    assert result["canary"] == {"percent": 100, "allowlist": []}
    async with db.SessionLocal() as session:
        row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.tenant_id == op.tenant))
        assert row is not None and row.revision == result["revision"] == 1
