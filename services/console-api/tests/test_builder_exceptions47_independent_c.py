"""Independent actual SQLite/HTTP exception exits; scripted extraction, native0."""

from uuid import uuid4

import httpx
import pytest
import test_builder_semantic_v5_service_integration as upstream
from fastapi import HTTPException
from sqlalchemy import select

from console_api import builder_semantic_runtime_v5 as bridge
from console_api import builder_semantic_service_v1 as service
from console_api import db

setup = upstream.setup
integrated = upstream.integrated
MESSAGE = '人设保持原文，模型local-qwen，执行器mock，配置{"tools":[],"extensions":{"null":null,"items":[false,1]}}'


def intent(env, turn):
    c, h, _, sid, _ = env
    p = turn["semantic_preview"]
    return c.post(
        f"/builder/semantic/sessions/{sid}/turns/{turn['id']}/intent-confirm",
        headers=h,
        json={"request_id": uuid4().hex, **{k: p[k] for k in ("preview_digest", "candidate_digest", "template_profile_digest")}},
    )


@pytest.mark.parametrize("integrated", ["v9"], indirect=True)
def test_current_permission_revoked_before_intent_creates_no_action(integrated, monkeypatch):
    c, h, _, sid, observed = integrated
    turn = upstream.plan(integrated, MESSAGE, 0)

    async def revoked(*args):
        raise HTTPException(403, "Independent current identity revoked")

    monkeypatch.setattr(service, "_identity", revoked)
    response = intent(integrated, turn)
    assert response.status_code == 403
    detail = c.get(f"/builder/sessions/{sid}", headers=h).json()
    assert detail["baseline"] is None and detail["actions"] == [] and len(observed) == 1


@pytest.mark.parametrize("integrated", ["v9"], indirect=True)
def test_lost_planning_response_get_reconcile_and_logical_cancel_do_not_redispatch(integrated, monkeypatch):
    c, h, _, sid, _ = integrated
    calls = []

    async def lost(*args):
        calls.append(1)
        raise httpx.ReadTimeout("Independent dropped result after possible remote dispatch")

    monkeypatch.setattr(bridge, "extract", lost)
    response = c.post(
        f"/builder/semantic/sessions/{sid}/turns", headers=h, json={"request_id": uuid4().hex, "message": MESSAGE, "expected_revision": 0}
    )
    assert response.status_code == 503
    for _ in range(2):
        body = c.get(f"/builder/semantic/sessions/{sid}/turns", headers=h).json()
        turn = body["turns"][-1]
        assert turn["state"] == "unknown" and turn["semantic_preview"] is None
        assert turn["result"]["retry_automatically"] is False
    result = c.post(f"/builder/semantic/sessions/{sid}/turns/{turn['id']}/cancel", headers=h, json={"input_digest": turn["input_digest"]})
    assert result.status_code == 200, result.text
    canceled = result.json()["turn"]
    assert canceled["state"] == "cancelled"
    assert canceled["result"]["logical_only"] is True and canceled["result"]["physical_stop_verified"] is False
    assert canceled["result"]["creates_run"] is True and canceled["result"]["runtime_admission_status"] == "unknown"
    assert len(calls) == 1
    detail = c.get(f"/builder/sessions/{sid}", headers=h).json()
    assert detail["baseline"] is None and detail["actions"] == []


@pytest.mark.parametrize("integrated", ["v9"], indirect=True)
def test_canceled_pending_action_cannot_be_saved_later(integrated):
    c, h, _, sid, observed = integrated
    turn = upstream.plan(integrated, MESSAGE, 0)
    response = intent(integrated, turn)
    assert response.status_code == 200, response.text
    action = response.json()["action"]
    assert c.post(f"/builder/sessions/{sid}/actions/{action['id']}/cancel", headers=h).status_code == 200
    stale = c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=h, json={"payload_digest": action["payload_digest"]})
    assert stale.status_code == 409
    detail = c.get(f"/builder/sessions/{sid}", headers=h).json()
    assert detail["baseline"] is None and detail["actions"][0]["state"] == "cancelled" and len(observed) == 1


@pytest.mark.parametrize("integrated", ["v9"], indirect=True)
def test_revision_race_never_overwrites_external_saved_value(integrated):
    c, h, op, sid, _ = integrated
    upstream.save(integrated, upstream.plan(integrated, MESSAGE, 0))
    turn = upstream.plan(integrated, "人设改成更新后人设， 其余保持", 1)
    response = intent(integrated, turn)
    assert response.status_code == 200, response.text
    action = response.json()["action"]

    async def move_revision():
        async with db.SessionLocal() as s:
            session = await s.get(db.BuilderSession, sid)
            row = await s.scalar(
                select(db.AgentVersion).where(
                    db.AgentVersion.agent_id == session.agent_id,
                    db.AgentVersion.version == session.version,
                    db.AgentVersion.tenant_id == op.tenant,
                )
            )
            row.system_prompt = "Independent concurrent value"
            await s.commit()

    c.portal.call(move_revision)
    stale = c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=h, json={"payload_digest": action["payload_digest"]})
    assert stale.status_code == 409
    detail = c.get(f"/builder/sessions/{sid}", headers=h).json()
    assert detail["baseline"]["system_prompt"] == "Independent concurrent value"
    assert detail["baseline"]["revision"] == 2
