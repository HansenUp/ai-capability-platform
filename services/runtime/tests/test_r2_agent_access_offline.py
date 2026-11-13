"""真实Runtime入口的可见范围与下线语义，签名测试身份、临时库、mock执行。"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import auth
from runtime.state import db
from runtime.state.db import Run


@pytest.fixture
def idp(monkeypatch: pytest.MonkeyPatch) -> Iterator[IdP]:
    provider = IdP()
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(auth.settings, auth_required=True, jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE),
    )
    auth.set_transport_for_tests(provider.transport())
    yield provider
    auth.set_transport_for_tests(None)


def user(idp: IdP, tenant: str, name="owner", **claims: Any) -> dict[str, str]:
    return bearer(idp.token({"sub": name, "tenant": tenant, **claims}))


@pytest.fixture
def foreign_tenant():
    return "access-foreign-" + uuid.uuid4().hex


@pytest.fixture
def published(client, idp):
    tenant = "access-" + uuid.uuid4().hex[:9]
    agent = "r2-agent-" + uuid.uuid4().hex[:9]
    admin = user(idp, tenant, "admin", realm_access={"roles": ["platform-admin"]})
    assert (
        client.post(
            "/admin/agents",
            headers=admin,
            json={
                "agent_id": agent,
                "version": "1",
                "tenant_id": tenant,
                "system_prompt": "mock",
                "harness": "mock",
                "config": {"tools": ["echo"]},
            },
        ).status_code
        == 201
    )
    response = client.post(f"/admin/agents/{agent}/versions/1/publish?tenant_id={tenant}", headers=admin, json={"eval_passed": True})
    assert response.status_code == 200, response.text
    return client, idp, tenant, agent, admin


def create(client, agent, headers):
    return client.post(
        "/v1/runs", headers=headers, json={"agent_id": agent, "input": [{"role": "user", "content": "local mock access test"}]}
    )


def test_visibility_default_off_and_admin_tenant_guards(published, monkeypatch, foreign_tenant):
    client, idp, tenant, agent, admin = published
    monkeypatch.delenv("RUNTIME_AGENT_ACCESS", raising=False)
    path = f"/admin/agents/{agent}/visibility?tenant_id={tenant}"
    assert client.put(path, headers=admin, json={"allowlist": ["owner"]}).status_code == 503
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
    assert client.put(path, headers=user(idp, tenant), json={"allowlist": ["owner"]}).status_code == 403
    assert (
        client.put(
            path, headers=user(idp, foreign_tenant, realm_access={"roles": ["platform-admin"]}), json={"allowlist": ["owner"]}
        ).status_code
        == 404
    )
    assert client.put(path, headers=admin, json={"allowlist": ["owner"]}).status_code == 200
    assert client.get("/v1/agents", headers=user(idp, foreign_tenant, "owner")).json() == []


@pytest.mark.parametrize(
    ("rule", "extra"),
    [
        ({"allowlist": ["owner"]}, {}),
        ({"roles": ["support"]}, {"realm_access": {"roles": ["support"]}}),
        ({"groups": ["/support"]}, {"groups": ["/support"]}),
    ],
)
def test_new_run_and_directory_use_current_verified_subject_role_and_group(published, monkeypatch, rule, extra):
    client, idp, tenant, agent, admin = published
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
    response = client.put(f"/admin/agents/{agent}/visibility?tenant_id={tenant}", headers=admin, json=rule)
    assert response.status_code == 200, response.text
    allowed = user(idp, tenant, "owner", **extra)
    denied = user(idp, tenant, "outsider")
    assert any(row["agent_id"] == agent for row in client.get("/v1/agents", headers=allowed).json())
    assert not any(row["agent_id"] == agent for row in client.get("/v1/agents", headers=denied).json())
    assert create(client, agent, denied).status_code == 404
    assert create(client, agent, allowed).status_code == 202
    # A user-supplied header cannot manufacture a signed role or group.
    assert create(client, agent, denied | {"X-AI-Groups": "/support", "X-AI-Roles": "support"}).status_code == 404


def test_visibility_change_does_not_revoke_existing_owner_run(published, monkeypatch):
    client, idp, tenant, agent, admin = published
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
    owner = user(idp, tenant)
    response = create(client, agent, owner)
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    assert (
        client.put(f"/admin/agents/{agent}/visibility?tenant_id={tenant}", headers=admin, json={"allowlist": ["someone-else"]}).status_code
        == 200
    )
    assert create(client, agent, owner).status_code == 404
    assert client.get(f"/v1/runs/{run_id}", headers=owner).status_code == 200
    assert client.get(f"/v1/runs/{run_id}/events", headers=owner).status_code == 200


def test_offline_only_stops_new_runs_and_keeps_inflight_version_snapshot(published):
    client, idp, tenant, agent, admin = published
    owner = user(idp, tenant)
    run_id = str(uuid.uuid4())

    async def seed():
        async with db.SessionLocal() as session:
            session.add(
                Run(
                    run_id=run_id,
                    tenant_id=tenant,
                    agent_id=agent,
                    agent_version="1",
                    model_alias="default-chat",
                    subject="human:owner",
                    state="working",
                )
            )
            await session.commit()

    client.portal.call(seed)
    request_id = str(uuid.uuid4())
    response = client.post(f"/admin/agents/{agent}/versions/1/offline?tenant_id={tenant}", headers=admin, json={"request_id": request_id})
    assert response.status_code == 200, response.text
    assert response.json()["inflight"] == "unchanged"
    assert create(client, agent, owner).status_code == 404
    assert not any(row["agent_id"] == agent for row in client.get("/v1/agents", headers=owner).json())
    assert client.get(f"/v1/runs/{run_id}", headers=owner).json()["state"] == "working"

    async def version_status():
        from sqlalchemy import select

        from runtime.state.db import AgentVersion

        async with db.SessionLocal() as session:
            return await session.scalar(
                select(AgentVersion.status).where(
                    AgentVersion.tenant_id == tenant, AgentVersion.agent_id == agent, AgentVersion.version == "1"
                )
            )

    assert client.portal.call(version_status) == "offline"


def test_offline_request_replay_is_bound_and_does_not_repeat_after_republish(published, foreign_tenant):
    client, idp, tenant, agent, admin = published
    request_id = str(uuid.uuid4())
    path = f"/admin/agents/{agent}/versions/1/offline?tenant_id={tenant}"
    assert client.post(path, headers=admin, json={"request_id": request_id}).status_code == 200
    assert (
        client.post(f"/admin/agents/{agent}/versions/1/publish?tenant_id={tenant}", headers=admin, json={"eval_passed": True}).status_code
        == 200
    )
    replay = client.post(path, headers=admin, json={"request_id": request_id})
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    assert any(row["agent_id"] == agent for row in client.get("/v1/agents", headers=user(idp, tenant)).json())
    different = client.post(
        f"/admin/agents/other-agent/versions/1/offline?tenant_id={tenant}", headers=admin, json={"request_id": request_id}
    )
    assert different.status_code == 409
    assert client.post(path, headers=user(idp, tenant), json={"request_id": str(uuid.uuid4())}).status_code == 403
    assert (
        client.post(
            path, headers=user(idp, foreign_tenant, realm_access={"roles": ["platform-admin"]}), json={"request_id": str(uuid.uuid4())}
        ).status_code
        == 404
    )
