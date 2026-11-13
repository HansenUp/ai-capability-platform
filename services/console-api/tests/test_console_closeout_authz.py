"""Current Console ownership and unknown-effect boundaries on real SQLite ledgers."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from test_r2_lifecycle_batches import ADMIN, action, confirm, prepare
from test_r2_lifecycle_batches import batches as batches

from console_api import lifecycle_batches as lb
from console_api.db import Audit, SessionLocal


@pytest.fixture
def scope(c):
    tenant = "closeout-" + uuid4().hex[:12]

    def headers(user="alice", role="ADMIN"):
        return {"X-Console-Tenant": tenant, "X-Console-User": user, "X-Console-Role": role}

    agents = ["visible-" + uuid4().hex[:8], "private-" + uuid4().hex[:8]]
    for user, agent in zip(("alice", "bob"), agents, strict=True):
        response = c.post(
            "/agents",
            headers=headers(user),
            json={
                "agent_id": agent,
                "version": "1",
                "system_prompt": "private-text-" + user,
                "config": {"presentation": {"owner": "private-owner-" + user}},
            },
        )
        assert response.status_code == 201, response.text
    return c, headers, agents


@pytest.mark.parametrize(
    "header,value",
    [
        ("X-Console-User", ""),
        ("X-Console-Tenant", ""),
        ("X-Console-Role", ""),
        ("X-Console-User", " alice"),
        ("X-Console-Tenant", "default "),
        ("X-Console-User", "x" * 129),
        ("X-Console-Tenant", "x" * 65),
        ("X-Console-User", "a\x00b"),
        ("X-Console-Role", "not-a-role"),
    ],
)
def test_invalid_explicit_identity_never_reaches_governance(c, header, value):
    response = c.get("/tenant-governance", headers={header: value})
    assert response.status_code == 401, response.text
    assert value not in response.text if value else True


@pytest.mark.parametrize("header", ["X-Console-User", "X-Console-Tenant", "X-Console-Role"])
def test_duplicate_identity_headers_are_rejected(c, header):
    response = c.get("/tenant-governance", headers=[(header, "alice"), (header, "bob")])
    assert response.status_code == 401, response.text
    assert "alice" not in response.text and "bob" not in response.text


def test_absent_identity_headers_keep_documented_development_defaults(c):
    response = c.get("/tenant-governance")
    assert response.status_code == 200 and response.json()["tenant_id"] == "default"


def test_audit_lists_never_disclose_unassigned_agent_objects_or_details(scope):
    c, headers, (visible, private) = scope
    for path in ("/audit", "/audit/search"):
        response = c.get(path, headers=headers())
        assert response.status_code == 200, response.text
        assert visible in response.text
        assert private not in response.text and "private-owner-bob" not in response.text
    hidden = c.get("/audit/search", headers=headers(), params={"object": private + "@1", "limit": 1})
    assert hidden.json()["items"] == [] and hidden.json()["next_before_id"] is None
    all_rows = c.get("/audit/search", headers=headers("governor", "TENANT_ADMIN")).json()["items"]
    foreign_row = next(row for row in all_rows if row["object"] == private + "@1")
    assert c.get("/audit/" + str(foreign_row["id"]), headers=headers()).status_code == 404


def test_audit_pagination_counts_only_currently_authorized_rows(scope):
    c, headers, (visible, _) = scope
    for number in range(3):
        assert (
            c.post("/agents", headers=headers(), json={"agent_id": visible, "version": "1", "system_prompt": str(number)}).status_code
            == 201
        )
    seen = []
    before = None
    for _ in range(10):
        response = c.get("/audit/search", headers=headers(), params={"limit": 1, **({"before_id": before} if before else {})})
        assert response.status_code == 200, response.text
        body = response.json()
        seen.extend(body["items"])
        assert all(row["object"] == visible + "@1" for row in body["items"])
        before = body["next_before_id"]
        if before is None:
            break
    assert len(seen) == 4 and len({row["id"] for row in seen}) == 4


def test_revoked_assignment_cannot_read_historical_audit_or_batch(scope, monkeypatch):
    c, headers, (agent, _) = scope
    monkeypatch.setenv("CONSOLE_ENV", "dev")
    monkeypatch.setenv("CONSOLE_LIFECYCLE_BATCHES", "1")
    from console_api import runtime_client

    monkeypatch.setattr(runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:8080")
    monkeypatch.setattr(runtime_client, "TOKEN_URL", None)
    prepared = c.post(
        "/lifecycle-batches",
        headers=headers(),
        json={"batch_id": str(uuid4()), "action": "publish", "items": [{"agent_id": agent, "version": "1", "eval_passed": True}]},
    )
    assert prepared.status_code == 201, prepared.text
    batch_id = prepared.json()["batch_id"]
    assert any(row["batch_id"] == batch_id for row in c.get("/lifecycle-batches", headers=headers()).json()["items"])
    audit_id = c.get("/audit/search", headers=headers()).json()["items"][0]["id"]
    revoked = c.put("/agents/" + agent + "/admins", headers=headers("governor", "TENANT_ADMIN"), json={"users": []})
    assert revoked.status_code == 200, revoked.text
    assert c.get("/audit", headers=headers()).json() == []
    assert c.get("/audit/search", headers=headers()).json()["items"] == []
    assert c.get("/audit/" + str(audit_id), headers=headers()).status_code == 404
    assert c.get("/lifecycle-batches/" + batch_id, headers=headers()).status_code == 404
    assert all(row["batch_id"] != batch_id for row in c.get("/lifecycle-batches", headers=headers()).json()["items"])


def test_user_and_foreign_tenant_do_not_expand_governance_access(scope):
    c, headers, (agent, _) = scope
    for path in ("/audit", "/audit/search", "/tenant-governance", "/tenant-governance/groups", "/agents/" + agent + "/admins"):
        assert c.get(path, headers=headers("alice", "USER")).status_code == 403
    foreign = headers("alice", "TENANT_ADMIN") | {"X-Console-Tenant": "foreign-" + uuid4().hex[:8]}
    assert c.get("/audit/search", headers=foreign).json()["items"] == []
    assert c.get("/agents/" + agent + "/admins", headers=foreign).status_code == 404


def test_callback_commit_then_conflict_keeps_unknown_claim_and_never_retries(batches, monkeypatch):
    client, c, agent, body, calls, _ = batches

    async def accepted_then_conflict(action, agent_id, version, parameters, op, digest):
        calls.append({"agent_id": agent_id})
        async with SessionLocal() as session:
            session.add(Audit(tenant_id=op.tenant, actor=op.user, action="test.accepted", object=agent_id, detail={"accepted": True}))
            await session.commit()
        raise HTTPException(409, "private downstream commit conflict must not be echoed")

    monkeypatch.setattr(lb, "_execute_callback", accepted_then_conflict)
    value = action(batches, prepare(batches)[0].json()).json()
    assert value["items"][0]["status"] == "UNKNOWN"
    assert value["items"][0]["result"]["effect"] == "unknown"
    assert "private downstream" not in str(value)
    assert action(batches, value).status_code == 409
    assert action(batches, value, "acknowledge").status_code == 409
    assert client.post(f"/lifecycle-batches/{value['batch_id']}/cancel", headers=ADMIN, json=confirm(value)).status_code == 409
    assert c.post("/agents", headers=ADMIN, json=body).status_code == 409

    async def persisted_effect_and_claim():
        async with SessionLocal() as session:
            assert await session.scalar(select(Audit.id).where(Audit.action == "test.accepted", Audit.object == agent)) is not None
            assert await session.get(lb.LifecycleClaim, ("default", agent)) is not None

    asyncio.run(persisted_effect_and_claim())
    batches[5]["observed"] = True
    observed = action(batches, value, "observe")
    assert observed.status_code == 200 and observed.json()["items"][0]["status"] == "OBSERVED"
    assert action(batches, observed.json(), "acknowledge").status_code == 200
    assert len(calls) == 1
