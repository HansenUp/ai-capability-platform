"""Independent adversarial audit resource-boundary checks (H)."""

from __future__ import annotations

import asyncio
from uuid import uuid4

from console_api.db import Audit, SessionLocal


def test_agent_id_delimiter_cannot_expand_audit_visibility(c):
    tenant = "h-" + uuid4().hex[:12]
    base = "h-agent-" + uuid4().hex[:10]
    foreign = base + "@private"

    def headers(user, role="ADMIN"):
        return {"X-Console-User": user, "X-Console-Role": role, "X-Console-Tenant": tenant}

    first = c.post("/agents", headers=headers("alice"), json={"agent_id": base, "version": "1", "system_prompt": "own"})
    other = c.post("/agents", headers=headers("bob"), json={"agent_id": foreign, "version": "1", "system_prompt": "PRIVATE_OTHER_AGENT_H"})
    assert first.status_code == other.status_code == 201
    visible = c.get("/audit/search", headers=headers("alice"))
    assert visible.status_code == 200
    assert all(row["object"] != foreign + "@1" for row in visible.json()["items"])
    legacy = c.get("/audit", headers=headers("alice"))
    assert all(row["object"] != foreign + "@1" for row in legacy.json())
    exact = c.get("/audit/search", headers=headers("alice"), params={"object": foreign + "@1"})
    assert exact.json()["items"] == [] and exact.json()["next_before_id"] is None
    governor = c.get("/audit/search", headers=headers("governor", "TENANT_ADMIN"), params={"object": foreign + "@1"})
    foreign_id = governor.json()["items"][0]["id"]
    assert c.get("/audit/" + str(foreign_id), headers=headers("alice")).status_code == 404


def test_authorized_agent_with_delimiter_remains_visible(c):
    tenant = "h-own-" + uuid4().hex[:10]
    agent = "h-own@" + uuid4().hex[:10]
    headers = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": tenant}
    created = c.post("/agents", headers=headers, json={"agent_id": agent, "version": "1", "system_prompt": "owned delimiter text"})
    assert created.status_code == 201
    result = c.get("/audit/search", headers=headers, params={"object": agent + "@1"})
    assert len(result.json()["items"]) == 1
    item = result.json()["items"][0]
    assert item["action"].startswith("agent.")
    assert c.get("/audit/" + str(item["id"]), headers=headers).status_code == 200


def test_unmarked_historical_audit_is_private_to_tenant_admin(c):
    tenant = "h-legacy-" + uuid4().hex[:10]
    agent = "h-history-" + uuid4().hex[:10]
    headers = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": tenant}
    assert c.post("/agents", headers=headers, json={"agent_id": agent, "version": "1"}).status_code == 201

    async def seed():
        async with SessionLocal() as session:
            row = Audit(
                tenant_id=tenant,
                actor="alice",
                action="agent.legacy",
                object=agent + "@1",
                detail={"private": "historical cannot be parsed safely"},
            )
            session.add(row)
            await session.commit()
            return row.id

    identifier = asyncio.run(seed())
    assert all(row["action"] != "agent.legacy" for row in c.get("/audit", headers=headers).json())
    assert c.get("/audit/search", headers=headers, params={"action": "agent.legacy"}).json()["items"] == []
    assert c.get("/audit/" + str(identifier), headers=headers).status_code == 404
    tenant_admin = headers | {"X-Console-Role": "TENANT_ADMIN"}
    assert c.get("/audit/" + str(identifier), headers=tenant_admin).status_code == 200
    assert len(c.get("/audit/search", headers=tenant_admin, params={"action": "agent.legacy"}).json()["items"]) == 1
