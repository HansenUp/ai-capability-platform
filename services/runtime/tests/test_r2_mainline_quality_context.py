"""Signed-human, current-ACL metadata without config bodies or implicit execution."""

from __future__ import annotations

import dataclasses

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, app_claims, bearer

from runtime.api import agent_access, auth, quality_context
from runtime.quality import common
from runtime.state import db


@pytest.fixture
async def context(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/candidate.db")
    async with engine.begin() as connection:
        await connection.run_sync(db.Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db, "SessionLocal", sessions)
    monkeypatch.setattr(agent_access, "SessionLocal", sessions)
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
    idp = IdP()
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(auth.settings, auth_required=True, jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE),
    )
    auth.set_transport_for_tests(idp.transport())
    app = FastAPI()
    app.include_router(quality_context.router)
    async with sessions() as session:
        for version, harness, status in [("1", "mock", "published"), ("2", "litellm", "draft")]:
            session.add(
                db.AgentVersion(
                    agent_id="candidate",
                    version=version,
                    tenant_id="mainline-test",
                    status=status,
                    harness=harness,
                    model_alias="private-model-alias",
                    system_prompt="PRIVATE_PROMPT",
                    rollout_percent=0,
                    rollout_allowlist=["human:alice"],
                    config={"extension": "PRIVATE_CONFIG", "model_versions": {}},
                )
            )
        session.add(db.AgentVersion(agent_id="other-tenant", version="1", tenant_id="foreign", harness="mock", config={}))
        session.add(
            agent_access.AgentAccess(tenant_id="mainline-test", agent_id="candidate", groups=[], roles=[], allowlist=["human:alice"])
        )
        await session.commit()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://candidate.test") as client:
            yield client, sessions, idp
    finally:
        auth.set_transport_for_tests(None)
        await engine.dispose()


def who(idp, sub="alice", tenant="mainline-test"):
    return bearer(idp.token({"sub": sub, "tenant": tenant}))


def path(agent="candidate", version="1"):
    return f"/v1/quality/agents/{agent}/versions/{version}/context"


async def test_returns_exact_regression_digests_and_no_private_payload(context):
    client, sessions, idp = context
    response = await client.get(path(), headers=who(idp))
    assert response.status_code == 200, response.text
    async with sessions() as session:
        row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == "candidate", db.AgentVersion.version == "1"))
        expected = {
            "agent_id": "candidate",
            "agent_version": "1",
            "status": "published",
            "rollout_percent": 0,
            "config_digest": common.config_digest(row),
            "snapshot_digest": common.snapshot_digest(row),
        }
    assert response.json() == expected
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["vary"] == "Authorization"
    assert all(value not in response.text for value in ["PRIVATE_PROMPT", "PRIVATE_CONFIG", "private-model-alias", "human:alice"])


async def test_selects_exact_non_model_free_draft_without_gateway_or_execution(context, monkeypatch):
    client, sessions, idp = context
    from runtime import model_versions

    async def forbidden_gateway(*args, **kwargs):
        raise AssertionError("metadata must not query model gateway")

    monkeypatch.setattr(model_versions, "current_pin", forbidden_gateway)
    response = await client.get(path(version="2"), headers=who(idp))
    assert response.status_code == 200 and response.json()["status"] == "draft"
    assert response.json()["agent_version"] == "2"
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(db.Run)) == 0
        assert await session.scalar(select(func.count()).select_from(db.Audit)) == 0
        row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == "candidate", db.AgentVersion.version == "2"))
        assert row.status == "draft" and row.revision == 1


async def test_unassigned_user_cannot_impersonate_operator_headers_or_query(context):
    client, _, idp = context
    response = await client.get(
        path(),
        headers=who(idp, "bob") | {"X-Console-User": "alice", "X-Console-Role": "PLATFORM_ADMIN"},
        params={"tenant": "mainline-test", "user": "alice"},
    )
    assert response.status_code == 404 and response.json() == {"detail": "quality Agent unavailable"}
    assert response.headers["cache-control"] == "no-store"


async def test_same_token_rechecks_current_access_after_revocation(context):
    client, sessions, idp = context
    headers = who(idp)
    assert (await client.get(path(), headers=headers)).status_code == 200
    async with sessions() as session:
        row = await session.scalar(select(agent_access.AgentAccess).where(agent_access.AgentAccess.agent_id == "candidate"))
        row.allowlist = ["human:someone-else"]
        await session.commit()
    response = await client.get(path(), headers=headers)
    assert response.status_code == 404 and "config_digest" not in response.text


@pytest.mark.parametrize(
    "agent,version,tenant",
    [("candidate", "missing", "mainline-test"), ("other-tenant", "1", "mainline-test"), ("candidate", "1", "foreign")],
)
async def test_missing_version_and_foreign_tenant_share_minimal_rejection(context, agent, version, tenant):
    client, _, idp = context
    response = await client.get(path(agent, version), headers=who(idp, tenant=tenant))
    assert response.status_code == 404 and response.json() == {"detail": "quality Agent unavailable"}
    assert response.headers["vary"] == "Authorization"


async def test_service_token_does_not_become_verified_human(context):
    client, _, idp = context
    response = await client.get(path(), headers=bearer(idp.token(app_claims(tenant="mainline-test"))))
    assert response.status_code == 403 and "config_digest" not in response.text


async def test_unauthenticated_operator_headers_do_not_authorize(context):
    client, _, _ = context
    response = await client.get(path(), headers={"X-Console-User": "alice", "X-Console-Role": "PLATFORM_ADMIN"})
    assert response.status_code == 401 and response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("agent,version", [("x" * 65, "1"), ("candidate", "x" * 33)])
async def test_invalid_path_is_private_and_not_cached(context, agent, version):
    client, _, idp = context
    response = await client.get(path(agent, version), headers=who(idp))
    assert response.status_code == 422 and response.json() == {"detail": "invalid quality request"}
    assert response.headers["cache-control"] == "no-store"
