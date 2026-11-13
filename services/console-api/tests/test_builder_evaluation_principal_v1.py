"""Actual local SQLite ownership and identity HTTP boundary, no business writes."""

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from test_builder_confirmation_observation_v1 import ledger  # noqa: F401 - fixture reuse

from console_api import builder_evaluation_principal_v1 as evaluation
from console_api import capability_catalog as catalog
from console_api import db

HEADERS = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": "test", "X-AI-User-Token": "synthetic-jwt"}
PATH = "/builder/evaluation-principal?agent_id=target&version=1"


@pytest.fixture
async def boundary(ledger, monkeypatch):  # noqa: F811 - pytest fixture
    monkeypatch.setattr(catalog, "SessionLocal", ledger.factory)
    monkeypatch.setattr(catalog.runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:9")
    state = {"calls": [], "status": 200, "subject": "human:alice", "tenant": "test", "auth_method": "user"}

    def identity(request):
        state["calls"].append((request.method, request.url.path, request.headers.get("Authorization")))
        return httpx.Response(
            state["status"],
            json={
                "protocol": "workbench-v1",
                "scope_id": "a" * 64,
                "subject": state["subject"],
                "tenant_id": state["tenant"],
                "auth_method": state["auth_method"],
                "actor": None,
                "client_id": None,
            },
        )

    monkeypatch.setattr(catalog, "_runtime_transport", httpx.MockTransport(identity))
    app = FastAPI()
    app.include_router(evaluation.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic") as client:
        yield client, ledger, state


async def test_verified_current_human_is_read_only_and_not_an_allowlist_update(boundary):
    client, stored, state = boundary
    response = await client.get(PATH, headers=HEADERS)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "protocol": evaluation.PROTOCOL,
        "agent_id": "target",
        "version": "1",
        "tenant_id": "test",
        "user_id": "alice",
        "subject": "human:alice",
        "verified": True,
        "source": "runtime-workbench-identity",
        "selection_is_authorization": False,
    }
    assert state["calls"] == [("GET", "/v1/workbench/identity", "Bearer synthetic-jwt")] * 2
    async with stored.factory() as s:
        target = await s.scalar(select(db.AgentVersion))
        assert target.canary_allowlist == [] and target.revision == 1 and target.status == "draft"


@pytest.mark.parametrize(
    "case,expected",
    [
        ("invalid_jwt", 401),
        ("revoked", 403),
        ("wrong_human", 403),
        ("wrong_tenant", 403),
        ("not_terminal_user", 502),
        ("unavailable", 502),
        ("unassigned", 403),
        ("missing_version", 404),
        ("protected", 403),
        ("missing_token", 401),
        ("user_role", 403),
    ],
)
async def test_current_identity_and_target_access_must_be_verified(boundary, case, expected):
    client, stored, state = boundary
    headers, path = dict(HEADERS), PATH
    if case == "invalid_jwt":
        state["status"] = 401
    elif case == "revoked":
        state["status"] = 403
    elif case == "wrong_human":
        state["subject"] = "human:bob"
    elif case == "wrong_tenant":
        state["tenant"] = "other"
    elif case == "not_terminal_user":
        state["auth_method"] = "client_credentials"
    elif case == "unavailable":
        state["status"] = 503
    elif case == "unassigned":
        async with stored.factory() as s:
            row = await s.scalar(select(db.UserAgent))
            await s.delete(row)
            await s.commit()
    elif case == "missing_version":
        path = PATH.replace("version=1", "version=2")
    elif case == "protected":
        path = PATH.replace("agent_id=target", "agent_id=platform-builder-protected")
    elif case == "missing_token":
        headers.pop("X-AI-User-Token")
    else:
        headers["X-Console-Role"] = "USER"
    response = await client.get(path, headers=headers)
    assert response.status_code == expected and response.headers["Cache-Control"] == "no-store"
    assert "human:alice" not in response.text


@pytest.mark.parametrize("suffix", ["&subject=human:bob", "&tenant_id=other", "&version=2", "&agent_id=other"])
async def test_subject_scope_and_duplicate_queries_cannot_override_verified_selection(boundary, suffix):
    client, _, state = boundary
    response = await client.get(PATH + suffix, headers=HEADERS)
    assert response.status_code == 400 and state["calls"] == []


@pytest.mark.parametrize("mutation", ["assignment", "target_config", "identity"])
async def test_second_identity_check_rejects_midread_revocation_or_drift(boundary, monkeypatch, mutation):
    client, stored, state = boundary
    original = catalog._identity

    async def current(token, op):
        result = await original(token, op)
        if len(state["calls"]) == 2:
            if mutation == "identity":
                from fastapi import HTTPException

                raise HTTPException(403, "Current identity revoked")
            async with stored.factory() as s:
                if mutation == "assignment":
                    row = await s.scalar(select(db.UserAgent))
                    await s.delete(row)
                else:
                    row = await s.scalar(select(db.AgentVersion))
                    row.system_prompt = "Concurrent target update"
                await s.commit()
        return result

    monkeypatch.setattr(catalog, "_identity", current)
    response = await client.get(PATH, headers=HEADERS)
    assert response.status_code == (409 if mutation == "target_config" else 403)
    assert "human:alice" not in response.text
