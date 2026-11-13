"""SQLite current ownership and Runtime HTTP observation boundaries; native0."""

from copy import deepcopy

import httpx
import pytest
from fastapi import Depends, FastAPI, Request
from sqlalchemy import delete, select
from test_builder_confirmation_observation_v1 import ledger  # noqa: F401

from console_api import builder_tool_compatibility_v1 as compat
from console_api import capability_catalog as catalog
from console_api import db
from console_api.auth import Operator, Role, require
from console_api.builder_contracts import payload_digest

HEADERS = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": "test", "X-AI-User-Token": "synthetic-current-jwt"}
PATH = "/builder/sessions/s/tool-compatibility"


@pytest.fixture
async def boundary(ledger, monkeypatch):  # noqa: F811
    monkeypatch.setattr(db, "SessionLocal", ledger.factory)
    monkeypatch.setattr(catalog.runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:9")
    state = {"calls": [], "identity_status": 200, "subject": "human:alice", "runtime_status": 200, "mutation": None, "reply_patch": {}}

    async def upstream(request):
        state["calls"].append((request.method, request.url.path, request.headers.get("Authorization")))
        assert request.headers.get("Authorization") == "Bearer synthetic-current-jwt"
        if request.url.path == "/v1/workbench/identity":
            return httpx.Response(
                state["identity_status"],
                json={
                    "protocol": "workbench-v1",
                    "scope_id": "a" * 64,
                    "subject": state["subject"],
                    "tenant_id": "test",
                    "auth_method": "user",
                    "actor": None,
                    "client_id": None,
                },
            )
        assert request.url.path == "/v1/builder/tool-compatibility" and request.method == "POST"
        import json

        body = json.loads(request.content)
        assert set(body) <= {"agent_id", "version", "payload", "profile", "expected_catalog_digest"}
        assert body["profile"] == compat.PROFILE
        state["outbound"] = deepcopy(body)
        if state["mutation"]:
            async with ledger.factory() as session:
                row = await session.scalar(select(db.AgentVersion))
                if state["mutation"] == "revision":
                    row.revision += 1
                elif state["mutation"] == "config":
                    row.config = {"tools": ["ticket.get"]}
                elif state["mutation"] == "unassigned":
                    await session.execute(delete(db.UserAgent))
                elif state["mutation"] == "session":
                    stored = await session.get(db.BuilderSession, "s")
                    stored.revision += 1
                await session.commit()
        if state["runtime_status"] != 200:
            return httpx.Response(state["runtime_status"], json={"detail": "controlled current-policy rejection"})
        tools = body["payload"]["config"].get("tools", ["echo"])
        mode = "inherit" if "tools" not in body["payload"]["config"] else "selected" if tools else "none"
        value = {
            "protocol": compat.PROTOCOL,
            "profile": compat.PROFILE,
            "agent_id": "target",
            "version": "1",
            "tenant_id": "test",
            "subject": "human:alice",
            "config_digest": payload_digest(body["payload"]),
            "tool_mode": mode,
            "effective_tools": tools,
            "configuration_support": {
                "status": "supported_configuration" if mode == "none" else "unsupported",
                "reason_codes": [] if mode == "none" else ["LOCAL_TEXT_REQUIRES_EXPLICIT_NO_TOOLS"],
            },
            "current_authorization": {
                "status": {"none": "not_applicable", "inherit": "not_checked", "selected": "verified_current_read"}[mode],
                "tools": [{"name": name, "schema_digest": "d" * 64, "decision": "allow"} for name in tools] if mode == "selected" else [],
            },
            "catalog_digest": "c" * 64,
            "authorizes_actions": False,
            "quality_eligible": False,
            "executes_actions": False,
            "snapshot_guaranteed": False,
        }
        value.update(state["reply_patch"])
        return httpx.Response(200, json=value)

    monkeypatch.setattr(catalog, "_runtime_transport", httpx.MockTransport(upstream))
    app = FastAPI()
    app.include_router(compat.router)

    @app.get("/agents/{agent_id}/versions/{version}/tool-compatibility")
    async def generic(agent_id: str, version: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
        return await compat.inspect_version(
            agent_id, version, request, op, expected_catalog_digest=request.query_params.get("expected_catalog_digest")
        )

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic") as client:
        yield client, ledger, state


@pytest.mark.parametrize("mode,tools", [("none", []), ("inherit", None), ("selected", ["ticket.get"])])
async def test_two_entries_preserve_saved_modes_and_separate_current_authorization(boundary, mode, tools):
    client, stored, state = boundary
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {} if tools is None else {"tools": tools}
        await session.commit()
        saved_revision = row.revision
    response = await client.get(PATH, headers=HEADERS)
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    generic = await client.get("/agents/target/versions/1/tool-compatibility", headers=HEADERS)
    assert {k: v for k, v in generic.json().items() if k != "console_binding"} == {
        k: v for k, v in response.json().items() if k != "console_binding"
    }
    assert response.json()["tool_mode"] == mode
    assert response.json()["console_binding"] == {"revision": saved_revision, "status": "draft", "session_revision": 1}
    assert generic.json()["console_binding"] == {"revision": saved_revision, "status": "draft", "session_revision": None}
    assert all(
        response.json()[key] is False for key in ("authorizes_actions", "quality_eligible", "executes_actions", "snapshot_guaranteed")
    )
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        assert row.config == ({} if tools is None else {"tools": tools}) and row.revision == saved_revision and row.status == "draft"
    assert all(call[2] == "Bearer synthetic-current-jwt" for call in state["calls"])


@pytest.mark.parametrize("mutation,status", [("revision", 409), ("config", 409), ("unassigned", 403), ("session", 409)])
async def test_await_drift_and_current_assignment_revocation_reject_old_observation(boundary, mutation, status):
    client, _, state = boundary
    state["mutation"] = mutation
    response = await client.get(PATH, headers=HEADERS)
    assert response.status_code == status, response.text
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    "field,value",
    [
        ("subject", "human:bob"),
        ("tenant_id", "other"),
        ("agent_id", "other"),
        ("config_digest", "e" * 64),
        ("authorizes_actions", True),
        ("executes_actions", True),
        ("quality_eligible", True),
        ("tool_mode", "selected"),
    ],
)
async def test_hostile_runtime_response_cannot_authorize_or_rebind_target(boundary, field, value):
    client, stored, state = boundary
    state["reply_patch"][field] = value
    response = await client.get(PATH, headers=HEADERS)
    assert response.status_code == 502 and response.headers["Cache-Control"] == "no-store"
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        assert row.revision == 1 and row.config == {"tools": []}


@pytest.mark.parametrize("status", [401, 403, 409, 502])
async def test_runtime_current_policy_failure_is_preserved_not_converted_to_none(boundary, status):
    client, stored, state = boundary
    state["runtime_status"] = status
    response = await client.get(PATH, headers=HEADERS)
    assert response.status_code == status and response.headers["Cache-Control"] == "no-store"
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        assert row.revision == 1 and row.status == "draft"


async def test_expected_observation_digest_and_query_scope_are_not_overrides(boundary):
    client, _, state = boundary
    response = await client.get(PATH + "?expected_catalog_digest=" + "c" * 64, headers=HEADERS)
    assert response.status_code == 200 and state["outbound"]["expected_catalog_digest"] == "c" * 64
    assert (await client.get(PATH + "?expected_catalog_digest=" + "d" * 64, headers=HEADERS)).status_code == 409
    assert (await client.get(PATH + "?expected_catalog_digest=invalid", headers=HEADERS)).status_code == 422
    assert (await client.get(PATH + "?tenant_id=other", headers=HEADERS)).status_code == 400


async def test_identity_rejected_before_tool_query_and_no_terminal_token_fallback(boundary):
    client, _, state = boundary
    state["identity_status"] = 401
    response = await client.get(PATH, headers=HEADERS)
    assert response.status_code == 401 and all(path == "/v1/workbench/identity" for _, path, _ in state["calls"])
    headers = {key: value for key, value in HEADERS.items() if key != "X-AI-User-Token"}
    assert (await client.get(PATH, headers=headers)).status_code == 401


async def test_prior_page_revision_is_not_hidden_by_fresh_success(boundary):
    client, stored, _ = boundary
    first = (await client.get(PATH, headers=HEADERS)).json()
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.system_prompt = "changed by another legitimate editor"
        await session.commit()
    fresh = (await client.get(PATH, headers=HEADERS)).json()
    assert fresh["console_binding"]["revision"] > first["console_binding"]["revision"]
    assert fresh["config_digest"] != first["config_digest"]
