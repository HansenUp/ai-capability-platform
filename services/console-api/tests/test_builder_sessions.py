"""Real Console HTTP transactions; the Runtime test transport does no draft write."""
import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, update


def scenario(c, *, target="draft"):
    headers = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": "builder-" + uuid4().hex}
    created = c.post("/builder/sessions", headers=headers, json={"agent_id": target, "version": "1"})
    assert created.status_code == 201, created.text
    sid = created.json()["session"]["id"]
    return headers, sid


def propose(c, h, sid, **changes):
    return c.post(f"/builder/sessions/{sid}/proposals", headers=h, json={
        "request_id": "request-1", "expected_revision": 0, "message": "只创建草稿，不发布。",
        "draft": {"system_prompt": "Be concise", "model_alias": "default-chat", "harness": None,
                  "config": {"tools": [], "extension": {"keep": True}}}, **changes})


def confirm(c, h, sid, action, **changes):
    return c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=h,
                  json={"payload_digest": action["payload_digest"], **changes})


def detail(c, h, sid):
    return c.get(f"/builder/sessions/{sid}", headers=h)


def test_proposal_is_persisted_without_draft_then_confirm_saves_shared_service_once(c):
    h, sid = scenario(c)
    assert c.get("/agents", headers=h).json() == []
    proposal = propose(c, h, sid)
    assert proposal.status_code == 201, proposal.text
    action = proposal.json()["action"]
    assert action["state"] == "pending" and action["diff"]
    assert action["payload"]["baseline"] is None
    assert action["payload"]["message"] == "只创建草稿，不发布。"
    assert c.get("/agents", headers=h).json() == []
    persisted = detail(c, h, sid).json()
    assert persisted["actions"][0] == action
    saved = confirm(c, h, sid, action)
    assert saved.status_code == 200, saved.text
    assert saved.json()["action"]["result"]["revision"] == 1
    assert saved.json()["action"]["state"] == "completed"
    receipt = c.get(f"/builder/sessions/{sid}/actions/{action['id']}", headers=h)
    assert receipt.status_code == 200 and receipt.json()["action"] == saved.json()["action"]
    replay = confirm(c, h, sid, action)
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    agents = c.get("/agents", headers=h).json()
    assert len(agents) == 1 and agents[0]["revision"] == 1
    assert agents[0]["config"]["extension"] == {"keep": True}
    assert detail(c, h, sid).json()["session"]["pending_action_id"] is None


def test_request_id_replay_and_mismatch_never_duplicate_proposal(c):
    h, sid = scenario(c)
    first = propose(c, h, sid).json()["action"]
    replay = propose(c, h, sid)
    assert replay.status_code == 201 and replay.json()["replayed"] is True
    assert replay.json()["action"]["id"] == first["id"]
    changed = propose(c, h, sid, message="different request intent")
    assert changed.status_code == 409
    assert len(detail(c, h, sid).json()["actions"]) == 1


def test_one_pending_and_cancel_then_new_proposal(c):
    h, sid = scenario(c)
    a = propose(c, h, sid).json()["action"]
    assert propose(c, h, sid, request_id="request-2").status_code == 409
    cancelled = c.post(f"/builder/sessions/{sid}/actions/{a['id']}/cancel", headers=h)
    assert cancelled.status_code == 200 and cancelled.json()["action"]["state"] == "cancelled"
    assert confirm(c, h, sid, a).status_code == 409
    assert propose(c, h, sid, request_id="request-2").status_code == 201
    assert c.get("/agents", headers=h).json() == []


def test_form_edit_after_proposal_conflicts_and_cannot_overwrite(c):
    h, sid = scenario(c)
    a = propose(c, h, sid).json()["action"]
    form = c.post("/agents", headers=h, json={"agent_id": "draft", "version": "1", "system_prompt": "form wins",
                                              "config": {"extension": 99}, "expected_revision": 0})
    assert form.status_code == 201
    assert confirm(c, h, sid, a).status_code == 409
    assert c.get("/agents", headers=h).json()[0]["system_prompt"] == "form wins"
    current = detail(c, h, sid).json()
    assert current["actions"][0]["state"] == "pending"
    assert current["baseline"]["revision"] == 1
    assert c.post(f"/builder/sessions/{sid}/actions/{a['id']}/cancel", headers=h).status_code == 200
    revised = propose(c, h, sid, request_id="request-2", expected_revision=1).json()["action"]
    assert revised["payload"]["baseline"]["system_prompt"] == "form wins"
    assert confirm(c, h, sid, revised).json()["action"]["result"]["revision"] == 2


@pytest.mark.parametrize("identity", [{"X-Console-User": "bob"}, {"X-Console-Tenant": "other-tenant"}])
def test_owner_tenant_isolation_even_for_privileged_role(c, identity):
    h, sid = scenario(c)
    a = propose(c, h, sid).json()["action"]
    changed = h | identity | {"X-Console-Role": "PLATFORM_ADMIN"}
    assert detail(c, changed, sid).status_code == 404
    assert confirm(c, changed, sid, a).status_code == 404
    assert c.get("/builder/sessions", headers=changed).json()["sessions"] == []


def test_role_revocation_rechecks_every_read_and_confirm(c):
    h, sid = scenario(c)
    a = propose(c, h, sid).json()["action"]
    revoked = h | {"X-Console-Role": "USER"}
    assert detail(c, revoked, sid).status_code == 403
    assert confirm(c, revoked, sid, a).status_code == 403
    assert propose(c, revoked, sid, request_id="second").status_code == 403
    assert c.get("/agents", headers=h).json() == []


def test_wrong_digest_and_unscoped_action_do_not_confirm(c):
    h, sid = scenario(c)
    a = propose(c, h, sid).json()["action"]
    assert confirm(c, h, sid, a, payload_digest="0" * 64).status_code == 409
    other = c.post("/builder/sessions", headers=h, json={"agent_id": "other", "version": "1"}).json()["session"]["id"]
    assert confirm(c, h, other, a).status_code == 404
    assert c.get("/agents", headers=h).json() == []


def test_expired_proposal_requires_new_confirmation(c):
    from console_api.db import BuilderActionRecord, SessionLocal
    h, sid = scenario(c)
    a = propose(c, h, sid).json()["action"]

    async def expire():
        async with SessionLocal() as s:
            stamp = datetime.now(UTC) - timedelta(minutes=20)
            await s.execute(update(BuilderActionRecord).where(BuilderActionRecord.id == a["id"]).values(
                created_at=stamp, expires_at=stamp + timedelta(minutes=15)))
            await s.commit()
    asyncio.run(expire())
    assert confirm(c, h, sid, a).status_code == 409
    assert c.get("/agents", headers=h).json() == []


def test_failure_after_shared_save_rolls_back_draft_claim_audit_and_allows_explicit_retry(c, monkeypatch):
    from console_api import builder_sessions as sessions
    from console_api.db import Audit, SessionLocal
    h, sid = scenario(c)
    a = propose(c, h, sid).json()["action"]
    original = sessions.save_draft

    async def fail_after_flush(*args, **kwargs):
        await original(*args, **kwargs)
        raise RuntimeError("injected interrupted local transaction")

    with monkeypatch.context() as patch:
        patch.setattr(sessions, "save_draft", fail_after_flush)
        with pytest.raises(RuntimeError, match="interrupted local"):
            confirm(c, h, sid, a)
    assert c.get("/agents", headers=h).json() == []
    assert detail(c, h, sid).json()["actions"][0]["state"] == "pending"

    async def audits():
        async with SessionLocal() as s:
            return list(await s.scalars(select(Audit).where(Audit.tenant_id == h["X-Console-Tenant"])))
    assert asyncio.run(audits()) == []
    assert confirm(c, h, sid, a).status_code == 200
    assert len(asyncio.run(audits())) == 1


@pytest.mark.parametrize("field,value", [("expected_revision", True), ("expected_revision", "0"),
                                         ("owner", "other"), ("tenant_id", "other")])
def test_invalid_proposals_rejected_without_draft(c, field, value):
    h, sid = scenario(c)
    assert propose(c, h, sid, **{field: value}).status_code == 422
    assert detail(c, h, sid).json()["actions"] == []
