"""租户配额与治理映射：真实临时DB、零IdP/模型调用。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from console_api import tenant_governance as governance
from console_api.auth import Operator, Role, require
from console_api.db import Agent, SessionLocal

ADMIN = {"X-Console-User": "governor", "X-Console-Role": "TENANT_ADMIN", "X-Console-Tenant": "unused"}


@pytest.fixture
def local(c):
    tenant = "governance-" + uuid4().hex[:10]
    app = FastAPI()
    app.include_router(governance.router)

    @app.post("/create-agent/{name}")
    async def create(name: str, op: Operator = Depends(require(Role.ADMIN))):
        async with SessionLocal() as session:
            await governance.enforce_agent_quota(session, op, name)
            row = await session.scalar(select(Agent).where(Agent.tenant_id == op.tenant, Agent.agent_id == name))
            if row is None:
                session.add(Agent(tenant_id=op.tenant, agent_id=name, created_by=op.user))
            await session.commit()
        return {"agent_id": name}

    with TestClient(app) as client:
        yield client, c, ADMIN | {"X-Console-Tenant": tenant}


def test_default_is_unlimited_and_current_tenant_scope(local):
    client, _, headers = local
    value = client.get("/tenant-governance", headers=headers).json()
    assert value["tenant_id"] == headers["X-Console-Tenant"]
    assert value["max_agents"] is None and value["current_agents"] == 0
    assert value["group_scope"] == "local_governance_mapping_not_idp"
    assert value["role_binding_scope"] == "existing_agent_admin_assignments"
    assert client.post("/create-agent/a", headers=headers).status_code == 200
    assert client.get("/tenant-governance", headers=headers).json()["current_agents"] == 1


def test_persist_quota_enforced_only_for_new_agents_and_isolated(local):
    client, _, headers = local
    body = {"display_name": "研发租户", "description": "本机", "max_agents": 1}
    saved = client.put("/tenant-governance", headers=headers, json=body)
    assert saved.status_code == 200
    assert client.post("/create-agent/a", headers=headers).status_code == 200
    assert client.post("/create-agent/a", headers=headers).status_code == 200
    assert client.post("/create-agent/b", headers=headers).status_code == 409
    other = headers | {"X-Console-Tenant": headers["X-Console-Tenant"] + "-other"}
    assert client.post("/create-agent/b", headers=other).status_code == 200
    assert client.get("/tenant-governance", headers=other).json()["max_agents"] is None
    assert client.get("/tenant-governance", headers=headers).json()["display_name"] == "研发租户"
    assert client.put("/tenant-governance", headers=headers, json=body | {"max_agents": None}).status_code == 200
    assert client.post("/create-agent/b", headers=headers).status_code == 200


def test_lowering_quota_does_not_delete_agents(local):
    client, _, headers = local
    assert client.post("/create-agent/a", headers=headers).status_code == 200
    assert client.put("/tenant-governance", headers=headers, json={"display_name": "租户", "max_agents": 0}).status_code == 200
    assert client.get("/tenant-governance", headers=headers).json()["current_agents"] == 1
    assert client.post("/create-agent/a", headers=headers).status_code == 200
    assert client.post("/create-agent/b", headers=headers).status_code == 409


@pytest.mark.parametrize("role", ["USER", "ADMIN"])
def test_governance_requires_tenant_admin(local, role):
    client, _, headers = local
    headers = headers | {"X-Console-Role": role}
    for path in ["/tenant-governance", "/tenant-governance/groups"]:
        response = client.get(path, headers=headers)
        assert response.status_code == 403
        assert response.headers["cache-control"] == "no-store"
    assert client.put("/tenant-governance", headers=headers, json={"display_name": "x", "max_agents": 1}).status_code == 403
    assert client.put("/tenant-governance/groups/g", headers=headers, json={"display_name": "x"}).status_code == 403


@pytest.mark.parametrize(
    "patch",
    [
        {"max_agents": -1},
        {"max_agents": True},
        {"max_agents": 1.5},
        {"max_agents": 100001},
        {"tenant_id": "foreign"},
        {"display_name": " "},
        {"display_name": "x\ny"},
    ],
)
def test_quota_validation_and_no_tenant_override(local, patch):
    client, _, headers = local
    response = client.put("/tenant-governance", headers=headers, json={"display_name": "本机", "max_agents": 1} | patch)
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/tenant-governance", headers=headers).json()["max_agents"] is None


def test_group_members_are_same_tenant_directory_ids_and_changes_are_audited(local):
    client, c, headers = local
    user = c.post(
        "/directory/users", headers=headers, json={"issuer": "https://idp.example", "subject": "alice", "display_name": "Alice"}
    ).json()
    body = {"display_name": "研发", "description": "仅治理映射", "member_ids": [user["id"]]}
    saved = client.put("/tenant-governance/groups/dev", headers=headers, json=body)
    assert saved.status_code == 200 and saved.json()["member_ids"] == [user["id"]]
    assert saved.json()["scope"] == "local_governance_mapping_not_idp"
    assert client.get("/tenant-governance/groups", headers=headers).json()["items"][0]["key"] == "dev"
    other = headers | {"X-Console-Tenant": headers["X-Console-Tenant"] + "-other"}
    assert client.get("/tenant-governance/groups", headers=other).json()["items"] == []
    assert client.put("/tenant-governance/groups/dev", headers=other, json=body).status_code == 422
    assert client.delete("/tenant-governance/groups/dev", headers=other).status_code == 404
    assert client.put("/tenant-governance/groups/dev", headers=headers, json=body | {"display_name": "产品"}).status_code == 200
    assert client.delete("/tenant-governance/groups/dev", headers=headers).json()["idp_authorization_changed"] is False
    assert client.get("/tenant-governance/groups", headers=headers).json()["items"] == []
    records = c.get("/audit/search?action=tenant.group.update", headers=headers).json()["items"]
    assert len(records) == 2 and records[0]["detail"]["before"]["display_name"] == "研发"
    assert records[0]["detail"]["after"]["display_name"] == "产品"
    assert all(r["detail"]["idp_authorization_changed"] is False for r in records)


@pytest.mark.parametrize(
    "change",
    [
        {"member_ids": [1, 1]},
        {"member_ids": [True]},
        {"member_ids": [0]},
        {"member_ids": [999999]},
        {"role": "PLATFORM_ADMIN"},
        {"display_name": "x\ny"},
    ],
)
def test_group_rejects_invalid_members_and_role_injection(local, change):
    client, _, headers = local
    assert client.put("/tenant-governance/groups/g", headers=headers, json={"display_name": "group"} | change).status_code == 422
    assert client.get("/tenant-governance/groups", headers=headers).json()["items"] == []
