"""Independent HTTP-to-real-Runner resource acceptance; no resolve or execution substitution."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import time
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, app_claims, bearer

from ai_contract import DoneEvent, RunState
from runtime import credentials
from runtime.api import auth, resource_mounts
from runtime.harness.mock import MockHarness
from runtime.loop import runner
from runtime.state.db import AgentVersion, SessionLocal
from runtime.state.eventlog import EventLog


@pytest.fixture
def flow(client, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    provider = IdP()
    monkeypatch.setenv("RUNTIME_RESOURCE_MOUNTS", "1")
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings, auth_required=True, runtime_env="dev", jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE
        ),
    )
    auth.set_transport_for_tests(provider.transport())
    state: dict[str, Any] = {
        "client": client,
        "idp": provider,
        "tenant": "execution-" + uuid.uuid4().hex[:12],
        "specs": {},
        "sessions": {},
        "turns": [],
        "pause_open": False,
        "pause_open_until": None,
        "after_turn": None,
        "boundary_callbacks": 0,
    }
    original_open, original_turn, original_resume = MockHarness.open_session, MockHarness.run_turn, MockHarness.resume

    async def open_session(self, spec):
        state["specs"][spec.run_id] = spec.model_copy(deep=True)
        session = await original_open(self, spec)
        state["sessions"][session.session_id] = spec.run_id
        if state["pause_open"]:
            deadline = state["pause_open_until"]
            await asyncio.sleep(2 if deadline is None else max(0, deadline - time.time()) + 0.15)
        return session

    async def resume(self, spec, events):
        state["specs"][spec.run_id] = spec.model_copy(deep=True)
        session = await original_resume(self, spec, events)
        state["sessions"][session.session_id] = spec.run_id
        return session

    async def run_turn(self, session, turn, tools, skills, hooks):
        state["turns"].append(state["sessions"][session.session_id])
        async for event in original_turn(self, session, turn, tools, skills, hooks):
            # Runner consumes DoneEvent and closes the stream without requesting a
            # next item. A callback after the generator loop is therefore not a
            # model-round boundary. Commit revocation before handing off the real
            # first round's terminal event, before any next MODEL_REQUEST.
            if isinstance(event, DoneEvent) and state["after_turn"]:
                callback, state["after_turn"] = state["after_turn"], None
                state["boundary_callbacks"] += 1
                await callback()
            yield event

    monkeypatch.setattr(MockHarness, "open_session", open_session)
    monkeypatch.setattr(MockHarness, "resume", resume)
    monkeypatch.setattr(MockHarness, "run_turn", run_turn)
    try:
        yield state
    finally:
        auth.set_transport_for_tests(None)


def who(flow, subject="owner", *, admin=False, **claims):
    body = {"tenant": flow["tenant"], "sub": subject, **claims}
    if admin:
        body["realm_access"] = {"roles": ["platform-admin"]}
    return bearer(flow["idp"].token(body))


def service(flow):
    return bearer(flow["idp"].token(app_claims("console-api", tenant=flow["tenant"], realm_access={"roles": ["platform-admin"]})))


def new_resource(flow, *, version="1", content="immutable resource body one", resource_id=None):
    body = {
        "kind": "knowledge",
        "resource_id": resource_id or "handbook-" + uuid.uuid4().hex[:8],
        "version": version,
        "title": "合成手册",
        "content": content,
        "synthetic": True,
        "subjects": ["human:owner"],
    }
    response = flow["client"].post("/admin/resource-versions", headers=who(flow, admin=True), json=body)
    assert response.status_code == 201, response.text
    return {key: response.json()[key] for key in ("kind", "resource_id", "version", "sha256")}


def draft(flow, mount, *, name=None):
    name = name or "mounted-" + uuid.uuid4().hex[:10]
    response = flow["client"].post(
        "/admin/agents",
        headers=who(flow, admin=True),
        json={
            "agent_id": name,
            "version": "1",
            "tenant_id": flow["tenant"],
            "harness": "mock",
            "system_prompt": "Answer using authorized material.",
            "config": {"tools": ["echo"], "resource_mounts": [mount]},
        },
    )
    assert response.status_code == 201, response.text
    return name


def publish(flow, name, *, headers=None):
    owner = who(flow)
    return flow["client"].post(
        f"/admin/agents/{name}/versions/1/publish?tenant_id={flow['tenant']}",
        headers=headers or (who(flow, admin=True) | {"X-AI-User-Token": owner["Authorization"][7:]}),
        json={"eval_passed": True},
    )


def ready(flow):
    mount = new_resource(flow)
    name = draft(flow, mount)
    response = publish(flow, name)
    assert response.status_code == 200, response.text
    return name, mount


def create_run(flow, name, *, headers=None, text="Explain the reference"):
    response = flow["client"].post(
        "/v1/runs",
        headers=headers or who(flow),
        json={"agent_id": name, "agent_version": "1", "input": [{"role": "user", "content": text}]},
    )
    assert response.status_code == 202, response.text
    return response.json()["run_id"]


def wait(flow, run_id, *states):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        response = flow["client"].get(f"/v1/runs/{run_id}", headers=who(flow, admin=True))
        assert response.status_code == 200, response.text
        value = response.json()
        if value["state"] in states:
            return value
        time.sleep(0.02)
    raise AssertionError(f"Run did not reach {states}: {value}")


def events(flow, run_id):
    response = flow["client"].get(f"/v1/runs/{run_id}/events", headers=who(flow, admin=True))
    assert response.status_code == 200, response.text
    return response.json()


def revoke(flow, mount):
    path = f"/admin/resource-versions/{mount['kind']}/{mount['resource_id']}/{mount['version']}/access"
    response = flow["client"].put(path, headers=who(flow, admin=True), json={"subjects": []})
    assert response.status_code == 200, response.text


def assert_no_model(flow, run_id, code):
    assert wait(flow, run_id, "failed")["state"] == "failed"
    rows = events(flow, run_id)
    assert not any(row["type"] == "model.request" for row in rows)
    assert any(row["type"] == "run.error" and row["payload"]["code"] == code for row in rows), rows
    assert run_id not in flow["turns"]


def test_real_publish_async_run_consumes_same_immutable_version_and_accounts_actual_retrieval(flow):
    name, mount = ready(flow)
    new_resource(flow, resource_id=mount["resource_id"], version="2", content="different future version two")
    run_id = create_run(flow, name)
    assert wait(flow, run_id, "completed")["state"] == "completed"
    spec = flow["specs"][run_id]
    actual = json.loads(spec.system_prompt.splitlines()[-1])
    assert {k: actual[k] for k in mount} == mount
    assert actual["content"] == "immutable resource body one"
    assert "different future version two" not in spec.system_prompt
    rows = events(flow, run_id)
    requests = [row["payload"] for row in rows if row["type"] == "model.request"]
    assert len(requests) == 1 and flow["turns"].count(run_id) == 1
    assert requests[0]["resource_mounts"][0]["sha256"] == mount["sha256"]
    assert requests[0]["resource_mounts"][0]["data_class"] == "internal"
    meter = requests[0]["context_metering"]
    assert meter["partitions"]["retrieval"]["status"] == "estimated"
    assert meter["partitions"]["retrieval"]["tokens"] > 0
    assert "immutable resource body one" not in json.dumps(rows)
    assert flow["idp"].fetches > 0


def test_revoked_after_publication_blocks_async_runner_before_model(flow):
    name, mount = ready(flow)
    revoke(flow, mount)
    assert_no_model(flow, create_run(flow, name), "RESOURCE_UNAVAILABLE")
    assert flow["specs"] == {}


def test_resource_sha_storage_corruption_blocks_execution_without_changing_snapshot(flow):
    name, mount = ready(flow)

    async def corrupt():
        async with SessionLocal() as session:
            row = await session.scalar(
                select(resource_mounts.ResourceVersion).where(
                    resource_mounts.ResourceVersion.tenant_id == flow["tenant"],
                    resource_mounts.ResourceVersion.resource_id == mount["resource_id"],
                )
            )
            row.sha256 = "0" * 64
            await session.commit()

    flow["client"].portal.call(corrupt)
    assert_no_model(flow, create_run(flow, name), "RESOURCE_VERSION_MISMATCH")


def test_expiry_after_session_open_is_rechecked_before_model_request(flow, monkeypatch):
    name, _ = ready(flow)
    monkeypatch.setattr(credentials, "settings", dataclasses.replace(credentials.settings, credential_min_ttl_s=0))
    flow["pause_open"] = True
    # Give the real Worker enough admission time, then hold the already-opened
    # session across the exact exp boundary. A 1-second integer expiry could
    # expire before queue admission and test credential renewal instead.
    expiry = int(time.time()) + 5
    flow["pause_open_until"] = expiry
    short = who(flow, exp=expiry)
    run_id = create_run(flow, name, headers=short)
    assert_no_model(flow, run_id, "RESOURCE_IDENTITY_INVALID")
    assert run_id in flow["specs"]


def test_service_management_publish_without_terminal_human_token_is_rejected(flow):
    name = draft(flow, new_resource(flow))
    response = publish(flow, name, headers=service(flow))
    assert response.status_code == 409 and "RESOURCE_HUMAN_REQUIRED" in response.text
    assert flow["turns"] == []


def test_cross_tenant_human_cannot_authorize_publication_or_create_run(flow):
    name, _ = ready(flow)
    foreign = who(flow, tenant=flow["tenant"] + "-foreign")
    response = publish(flow, name, headers=service(flow) | {"X-AI-User-Token": foreign["Authorization"][7:]})
    assert response.status_code == 409 and "RESOURCE_IDENTITY_INVALID" in response.text
    run = flow["client"].post("/v1/runs", headers=foreign, json={"agent_id": name, "input": [{"role": "user", "content": "x"}]})
    assert run.status_code == 404
    assert flow["turns"] == []


def test_wrong_frozen_sha_is_rejected_at_publish_without_mutating_draft(flow):
    mount = new_resource(flow)
    name = draft(flow, mount | {"sha256": "0" * 64})
    response = publish(flow, name)
    assert response.status_code == 409 and "RESOURCE_VERSION_MISMATCH" in response.text

    async def status():
        async with SessionLocal() as session:
            row = await session.scalar(select(AgentVersion).where(AgentVersion.agent_id == name))
            return row.status

    assert flow["client"].portal.call(status) == "draft"
    assert flow["turns"] == []


def test_invalid_expired_human_token_cannot_be_used_to_publish(flow):
    name = draft(flow, new_resource(flow))
    expired = flow["idp"].token({"sub": "owner", "tenant": flow["tenant"], "exp": int(time.time()) - 2})
    response = publish(flow, name, headers=service(flow) | {"X-AI-User-Token": expired})
    assert response.status_code == 409 and "RESOURCE_IDENTITY_INVALID" in response.text
    assert flow["turns"] == []


def test_service_or_missing_human_run_credentials_cannot_consume_resources(flow):
    name, _ = ready(flow)
    response = flow["client"].post("/v1/runs", json={"agent_id": name, "input": [{"role": "user", "content": "x"}]})
    assert response.status_code == 401
    assert_no_model(flow, create_run(flow, name, headers=service(flow)), "RESOURCE_HUMAN_REQUIRED")


def seed_working(flow, name):
    initial = [{"role": "user", "content": "Resume exact source version"}]

    async def seed():
        async with SessionLocal() as session:
            agent = await session.scalar(select(AgentVersion).where(AgentVersion.agent_id == name))
            run_id = await runner.persist_run(session, agent, "human:owner", None, initial_messages=initial)
            await EventLog(session).transition(run_id, RunState.WORKING, "interrupted before first model")
            await session.commit()
            return run_id

    return flow["client"].portal.call(seed), initial


def test_resume_rechecks_current_acl_and_does_not_open_or_call_harness_if_revoked(flow):
    name, mount = ready(flow)
    run_id, initial = seed_working(flow, name)
    revoke(flow, mount)
    response = flow["client"].post(f"/v1/runs/{run_id}/resume", headers=who(flow), json={"messages": initial})
    assert response.status_code == 200 and "RESOURCE_UNAVAILABLE" in response.text
    assert_no_model(flow, run_id, "RESOURCE_UNAVAILABLE")
    assert run_id not in flow["specs"]


def test_resume_with_valid_current_authorization_consumes_frozen_content(flow):
    name, mount = ready(flow)
    run_id, initial = seed_working(flow, name)
    response = flow["client"].post(f"/v1/runs/{run_id}/resume", headers=who(flow), json={"messages": initial})
    assert response.status_code == 200, response.text
    assert wait(flow, run_id, "completed")["state"] == "completed"
    assert flow["turns"].count(run_id) == 1
    actual = json.loads(flow["specs"][run_id].system_prompt.splitlines()[-1])
    assert actual["sha256"] == mount["sha256"] and actual["content"] == "immutable resource body one"


def test_revocation_between_model_rounds_blocks_next_request_and_turn(flow):
    name, mount = ready(flow)

    async def revoke_over_real_router():
        from runtime.main import app

        path = f"/admin/resource-versions/{mount['kind']}/{mount['resource_id']}/{mount['version']}/access"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://runtime.local") as client:
            response = await client.put(path, headers=who(flow, admin=True), json={"subjects": []})
            assert response.status_code == 200, response.text

    flow["after_turn"] = revoke_over_real_router
    run_id = create_run(flow, name, text='!tool echo {"text":"first-round-result"}')
    assert wait(flow, run_id, "failed")["state"] == "failed"
    assert flow["boundary_callbacks"] == 1
    catalog = flow["client"].get("/v1/resources/catalog", headers=who(flow))
    assert catalog.status_code == 200 and catalog.json()["items"] == []
    rows = events(flow, run_id)
    assert sum(row["type"] == "model.request" for row in rows) == 1
    assert flow["turns"].count(run_id) == 1
    assert any(row["type"] == "run.error" and row["payload"]["code"] == "RESOURCE_UNAVAILABLE" for row in rows)
