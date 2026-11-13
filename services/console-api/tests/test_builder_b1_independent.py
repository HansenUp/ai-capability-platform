"""Independent B1 attacks at the real Console HTTP/transaction boundary.

Only deliberately interrupted ledger state is injected directly. Ordinary drafts,
sessions, proposals, confirmations and assignment revocation use product APIs.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import select, update


def identity():
    return {"X-Console-User": "alice", "X-Console-Role": "ADMIN",
            "X-Console-Tenant": "independent-" + uuid4().hex}


def new_session(c, h):
    r = c.post("/builder/sessions", headers=h, json={"agent_id": "target", "version": "1"})
    assert r.status_code == 201, r.text
    return r.json()["session"]["id"]


def proposal(c, h, sid, revision=0, config=None):
    r = c.post(f"/builder/sessions/{sid}/proposals", headers=h, json={
        "request_id": uuid4().hex, "expected_revision": revision, "message": "只保存我确认的完整草稿",
        "draft": {"system_prompt": "independent persona", "model_alias": "default-chat", "harness": None,
                  "config": config if config is not None else {"x_extension": {"nested": [1, True, None]}}}})
    assert r.status_code == 201, r.text
    return r.json()["action"]


def confirm(c, h, sid, a):
    return c.post(f"/builder/sessions/{sid}/actions/{a['id']}/confirm", headers=h,
                  json={"payload_digest": a["payload_digest"]})


def ledger(c, h, sid):
    r = c.get(f"/builder/sessions/{sid}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def audit_count(h):
    from console_api.db import Audit, SessionLocal

    async def read():
        async with SessionLocal() as s:
            return len(list(await s.scalars(select(Audit).where(
                Audit.tenant_id == h["X-Console-Tenant"], Audit.action == "agent.create"))))
    return asyncio.run(read())


def test_concurrent_double_confirmation_commits_one_draft_and_one_audit(c):
    h = identity()
    sid = new_session(c, h)
    a = proposal(c, h, sid)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(confirm, c, h, sid, a) for _ in range(2)]
        responses = [f.result(timeout=10) for f in futures]
    assert all(r.status_code in (200, 409) for r in responses), [r.text for r in responses]
    assert any(r.status_code == 200 for r in responses)
    state = ledger(c, h, sid)
    assert state["actions"][0]["state"] == "completed"
    assert state["baseline"]["revision"] == 1
    assert state["baseline"]["config"] == {"x_extension": {"nested": [1, True, None]}}
    assert audit_count(h) == 1


def test_concurrent_confirm_cancel_has_one_terminal_outcome(c):
    h = identity()
    sid = new_session(c, h)
    a = proposal(c, h, sid)
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(confirm, c, h, sid, a)
        f2 = pool.submit(c.post, f"/builder/sessions/{sid}/actions/{a['id']}/cancel", headers=h)
        responses = [f1.result(timeout=10), f2.result(timeout=10)]
    assert sorted(r.status_code for r in responses) == [200, 409]
    state = ledger(c, h, sid)
    action = state["actions"][0]
    assert state["session"]["pending_action_id"] is None
    assert action["state"] in ("completed", "cancelled")
    assert (state["baseline"] is not None) == (action["state"] == "completed")
    assert audit_count(h) == (1 if action["state"] == "completed" else 0)


def test_two_sessions_competing_create_only_never_overwrite(c):
    h = identity()
    sid1, sid2 = new_session(c, h), new_session(c, h)
    a1, a2 = proposal(c, h, sid1), proposal(c, h, sid2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1, f2 = pool.submit(confirm, c, h, sid1, a1), pool.submit(confirm, c, h, sid2, a2)
        responses = [f1.result(timeout=10), f2.result(timeout=10)]
    assert sorted(r.status_code for r in responses) == [200, 409]
    rows = c.get("/agents", headers=h).json()
    assert len(rows) == 1 and rows[0]["revision"] == 1
    assert audit_count(h) == 1


def test_assignment_revoked_after_proposal_blocks_detail_confirm_and_receipt(c):
    h = identity()
    created = c.post("/agents", headers=h, json={"agent_id": "target", "version": "1", "expected_revision": 0})
    assert created.status_code == 201
    sid = new_session(c, h)
    a = proposal(c, h, sid, revision=1)
    admin = h | {"X-Console-User": "tenant-admin", "X-Console-Role": "TENANT_ADMIN"}
    revoked = c.put("/agents/target/admins", headers=admin, json={"users": []})
    assert revoked.status_code == 200, revoked.text
    assert c.get(f"/builder/sessions/{sid}", headers=h).status_code == 403
    assert confirm(c, h, sid, a).status_code == 403
    assert c.get(f"/builder/sessions/{sid}/actions/{a['id']}", headers=h).status_code == 403
    assert c.get("/builder/sessions", headers=h).json()["sessions"] == []
    rows = c.get("/agents", headers=admin).json()
    assert rows[0]["revision"] == 1 and rows[0]["system_prompt"] == ""


@pytest.mark.parametrize("state", ["unknown", "executing"])
def test_interrupted_nonpending_ledger_is_readable_but_never_redispatched(c, state):
    from console_api.db import BuilderActionRecord, SessionLocal
    h = identity()
    sid = new_session(c, h)
    a = proposal(c, h, sid)

    async def interrupt():
        async with SessionLocal() as s:
            await s.execute(update(BuilderActionRecord).where(BuilderActionRecord.id == a["id"]).values(state=state))
            await s.commit()
    asyncio.run(interrupt())
    assert confirm(c, h, sid, a).status_code == 409
    assert c.post(f"/builder/sessions/{sid}/actions/{a['id']}/cancel", headers=h).status_code == 409
    assert ledger(c, h, sid)["actions"][0]["state"] == state
    assert c.get("/agents", headers=h).json() == [] and audit_count(h) == 0


def test_resource_permission_rechecked_at_confirm_and_failed_transaction_stays_pending(c, monkeypatch):
    from fastapi import HTTPException
    from console_api import resource_mounts
    h = identity()
    sid = new_session(c, h)
    config = {"resource_mounts": [{"kind": "knowledge", "resource_id": "r", "version": "1", "sha256": "a" * 64}]}
    a = proposal(c, h, sid, config=config)
    calls = []

    async def revoked(value, op, request):
        calls.append((value, op.tenant, request.url.path))
        raise HTTPException(403, "resource permission revoked")
    monkeypatch.setattr(resource_mounts, "validate_config", revoked)
    assert confirm(c, h, sid, a).status_code == 403
    assert calls and calls[0][0] == config
    assert ledger(c, h, sid)["actions"][0]["state"] == "pending"
    assert c.get("/agents", headers=h).json() == [] and audit_count(h) == 0


@pytest.mark.parametrize("case", ["forbidden", "missing", "invalid"])
def test_builder_denials_are_not_cacheable(c, case):
    h = identity()
    if case == "forbidden":
        response = c.get("/builder/sessions", headers=h | {"X-Console-Role": "USER"})
        assert response.status_code == 403
    elif case == "missing":
        response = c.get("/builder/sessions/does-not-exist", headers=h)
        assert response.status_code == 404
    else:
        response = c.post("/builder/sessions", headers=h, json={"agent_id": "target", "version": "1", "tenant_id": "wrong"})
        assert response.status_code == 422
    assert response.headers.get("cache-control") == "no-store"
