"""Independent CAS rejection checks at API + real transaction boundaries."""
from __future__ import annotations

import uuid

from sqlalchemy import func, select

from console_api.db import Agent, AgentVersion, Audit, SessionLocal, UserAgent


def _headers():
    return {"X-Console-User": "independent-editor", "X-Console-Role": "ADMIN", "X-Console-Tenant": "independent-" + uuid.uuid4().hex}


def _counts(c, tenant):
    async def read():
        async with SessionLocal() as session:
            return tuple([await session.scalar(select(func.count()).select_from(model).where(model.tenant_id == tenant))
                          for model in (Agent, AgentVersion, UserAgent, Audit)])
    return c.portal.call(read)


def test_revision_conflict_rolls_back_new_agent_assignment_and_audit(c):
    headers = _headers()
    initial = _counts(c, headers["X-Console-Tenant"])
    body = {"agent_id": "not-created", "version": "1", "system_prompt": "should not persist", "expected_revision": 7}
    response = c.post("/agents", headers=headers, json=body)
    assert response.status_code == 409
    assert _counts(c, headers["X-Console-Tenant"]) == initial
    # A rejected transaction must not leave ownership or quota state blocking a valid create.
    response = c.post("/agents", headers=headers, json=body | {"expected_revision": 0})
    assert response.status_code == 201 and response.json()["revision"] == 1
    assert _counts(c, headers["X-Console-Tenant"]) == (1, 1, 1, 1)


def test_revision_cannot_disclose_or_modify_another_tenants_version(c):
    owner, other = _headers(), _headers()
    body = {"agent_id": "same-id", "version": "1", "system_prompt": "owner content", "expected_revision": 0}
    assert c.post("/agents", headers=owner, json=body).status_code == 201
    response = c.post("/agents", headers=other, json=body | {"expected_revision": 1, "system_prompt": "intruder"})
    assert response.status_code == 409
    assert _counts(c, other["X-Console-Tenant"]) == (0, 0, 0, 0)
    assert c.get("/agents", headers=owner).json()[0]["system_prompt"] == "owner content"
    # Create-only is scoped to own tenant, not blocked by another tenant's identical ID.
    assert c.post("/agents", headers=other, json=body | {"system_prompt": "own content"}).status_code == 201
    assert c.get("/agents", headers=other).json()[0]["system_prompt"] == "own content"


def test_matching_revision_never_mutates_published_snapshot(c):
    headers = _headers()
    body = {"agent_id": "immutable", "version": "1", "system_prompt": "published input", "expected_revision": 0}
    assert c.post("/agents", headers=headers, json=body).status_code == 201
    assert c.post("/agents/immutable/versions/1/publish", headers=headers, json={"eval_passed": True}).status_code == 200
    row = c.get("/agents", headers=headers).json()[0]
    before = _counts(c, headers["X-Console-Tenant"])
    response = c.post("/agents", headers=headers, json=body | {"expected_revision": row["revision"], "system_prompt": "overwrite"})
    assert response.status_code == 409
    assert _counts(c, headers["X-Console-Tenant"]) == before
    assert c.get("/agents", headers=headers).json()[0] == row


def test_racing_create_only_requests_resolve_to_one_success_and_one_conflict(c, monkeypatch):
    """Force both readers to miss a new version before either insert commits."""
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy.ext.asyncio import AsyncSession

    from console_api import tenant_governance

    headers = _headers()
    body = {"agent_id": "race", "version": "1", "expected_revision": 0}
    assert c.post("/agents", headers=headers, json=body).status_code == 201
    entered = {key: threading.Event() for key in ("first", "second")}
    release = {key: asyncio.Event() for key in ("first", "second")}
    commit = AsyncSession.commit

    async def existing_agent_quota_only(session, op, aid):
        assert op.tenant == headers["X-Console-Tenant"] and aid == "race"
        assert await session.scalar(select(Agent.id).where(Agent.tenant_id == op.tenant, Agent.agent_id == aid)) is not None

    async def pause_commit(session):
        for row in session.new:
            if isinstance(row, AgentVersion) and row.tenant_id == headers["X-Console-Tenant"] and row.version == "2":
                entered[row.system_prompt].set()
                await release[row.system_prompt].wait()
                break
        await commit(session)

    monkeypatch.setattr(tenant_governance, "enforce_agent_quota", existing_agent_quota_only)
    monkeypatch.setattr(AsyncSession, "commit", pause_commit)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(c.post, "/agents", headers=headers, json=body | {"version": "2", "system_prompt": "first"})
        second = pool.submit(c.post, "/agents", headers=headers, json=body | {"version": "2", "system_prompt": "second"})
        try:
            assert all(signal.wait(5) for signal in entered.values())
            c.portal.call(release["first"].set)
            assert first.result(timeout=10).status_code == 201
            c.portal.call(release["second"].set)
            assert second.result(timeout=10).status_code == 409
        finally:
            for signal in release.values():
                c.portal.call(signal.set)
    rows = c.get("/agents", headers=headers).json()
    assert len(rows) == 2
    assert next(row for row in rows if row["version"] == "2")["system_prompt"] == "first"


def test_unrelated_integrity_error_on_existing_draft_is_not_creation_conflict(c, monkeypatch):
    import pytest
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.ext.asyncio import AsyncSession

    headers = _headers()
    body = {"agent_id": "existing", "version": "1", "expected_revision": 0}
    assert c.post("/agents", headers=headers, json=body).status_code == 201
    before = _counts(c, headers["X-Console-Tenant"])
    commit = AsyncSession.commit

    async def failed_commit(session):
        if any(isinstance(row, AgentVersion) and row.tenant_id == headers["X-Console-Tenant"] for row in session.dirty):
            raise IntegrityError("unrelated synthetic audit constraint", {}, Exception("unrelated"))
        await commit(session)

    monkeypatch.setattr(AsyncSession, "commit", failed_commit)
    with pytest.raises(IntegrityError):
        c.post("/agents", headers=headers, json=body | {"expected_revision": 1, "system_prompt": "not committed"})
    assert _counts(c, headers["X-Console-Tenant"]) == before
    assert c.get("/agents", headers=headers).json()[0]["system_prompt"] == ""
