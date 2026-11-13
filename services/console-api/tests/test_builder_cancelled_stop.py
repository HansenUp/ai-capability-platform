"""Actual production ASGI/SQLite + HMAC private control transport, zero model."""

import json
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from ai_contract.builder_managed_transport import HEADER, verify_packet
from console_api import builder_cancelled_stop as stage
from console_api import builder_managed_client as client
from console_api import db
from console_api.builder_contracts import payload_digest


@pytest.fixture(params=[
    ("managed-builder-v12", "builder-managed-tool-decision-v20"),
    ("managed-builder-v13", "builder-managed-tool-decision-v21"),
    ("managed-builder-v14", "builder-managed-tool-decision-v22"),
])
def flow(c, monkeypatch, request):
    version, policy = request.param
    tenant = uuid4().hex
    headers = {"X-Console-User": "alice", "X-Console-Tenant": tenant, "X-Console-Role": "ADMIN", "X-AI-User-Token": "synthetic-stop-user"}
    sid = c.post("/builder/sessions", headers=headers, json={"agent_id": "local-stop-target", "version": "1"}).json()["session"]["id"]
    tid = uuid4().hex
    rid = "run_" + uuid4().hex
    pins = {"planner_manifest_digest": "1" * 64, "planner_resource_contract_digest": "2" * 64}
    if version == "managed-builder-v14":
        from console_api.builder_managed_native_proof import NATIVE_PINS
        pins.update(NATIVE_PINS)
    planner = {"message": "synthetic stop source", "history": [], "baseline": None, "capabilities": None}
    binding = {
        "run_id": rid,
        "definition_digest": "d" * 64,
        "session_revision": 1,
        "baseline_digest": payload_digest(None),
        "agent_version": version,
        "planning_policy": policy,
        **pins,
    }

    if version == "managed-builder-v14":
        binding["planner_input_digest"] = payload_digest(planner)

    async def seed():
        async with db.SessionLocal() as s:
            s.add(
                db.BuilderConversationTurn(
                    id=tid,
                    session_id=sid,
                    tenant_id=tenant,
                    user_id="alice",
                    request_id="original-stop",
                    state="cancelled",
                    input_digest="a" * 64,
                    input={"managed_run": binding, "planner_input": planner},
                )
            )
            await s.commit()

    c.portal.call(seed)
    identity_calls = []
    controls = []
    state = {"runtime": "working", "unknown": None, "mutate": None}

    async def identity(token, op):
        identity_calls.append(1)
        if token != "synthetic-stop-user" or op.user != "alice" or op.tenant != tenant:  # noqa: S105 - synthetic identity fixture.
            raise HTTPException(403, "synthetic mismatch")

    monkeypatch.setattr(stage.conversation, "current_identity", identity)
    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME", "1")
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "f" * 64)

    def receipt():
        return {
            "run_id": rid,
            "session_id": sid,
            "turn_id": tid,
            "state": state["runtime"],
            "complete": state["runtime"] in stage.TERMINAL,
            "items": [],
            "result": None,
            "managed_run": {
                "run_id": rid,
                "agent_id": "platform-builder-synthetic",
                "version": version,
                "definition_digest": "d" * 64,
                "state": state["runtime"],
                "last_seq": 3,
            },
            "metadata": {
                "tenant_id": tenant,
                "subject": "human:alice",
                "definition_digest": "d" * 64,
                "input_digest": payload_digest(planner),
                "agent_version": version,
                "planning_policy": policy,
                **pins,
            },
        }

    async def remote(request):
        body = json.loads(request.content)
        verify_packet(request.headers[HEADER], body, tenant=tenant, subject="human:alice", session_id=sid)
        assert request.headers["Authorization"] == "Bearer synthetic-stop-user"
        assert body["run_id"] == rid and body["session_id"] == sid and body["turn_id"] == tid
        kind = request.url.path.rsplit("/", 1)[-1]
        controls.append(kind)
        assert kind in {"inspect", "cancel"}
        if state["unknown"] == kind:
            raise httpx.ReadTimeout("synthetic dropped control", request=request)
        if kind == "cancel":
            state["runtime"] = "canceled"
            if state.get("drop_after_cancel"):
                raise httpx.ReadTimeout("synthetic committed cancel receipt lost", request=request)
        value = receipt()
        if state["mutate"]:
            state["mutate"](value)
        return httpx.Response(200, json=value)

    monkeypatch.setattr(client, "_transport", httpx.MockTransport(remote))
    path = f"/builder/sessions/{sid}/conversation/{tid}/stop-recovery"

    def post(preview, **changes):
        return c.post(
            path,
            headers=headers,
            json={"confirmed": True, "run_id": rid, "definition_digest": "d" * 64, "basis_digest": preview["basis_digest"], **changes},
        )

    return c, headers, sid, tid, rid, state, controls, path, post, identity_calls


def test_same_owned_original_run_only_cancelled_after_new_human_confirmation(flow):
    c, headers, sid, tid, rid, state, controls, path, post, _ = flow
    preview = c.get(path, headers=headers)
    assert preview.status_code == 200 and preview.headers["cache-control"] == "no-store"
    value = preview.json()
    assert value["eligible"] and value["scope"]["run_id"] == rid
    assert value["scope"]["planner_manifest_digest"] == "1" * 64
    result = post(value)
    assert result.status_code == 200, result.text
    answer = result.json()
    assert answer["runtime_state"] == "canceled" and answer["stop_requested"] is True
    assert answer["inference_physically_stopped"] is False and answer["authorizes_new_run"] is False
    assert controls == ["inspect", "inspect", "cancel"]
    repeated = post(value)
    assert repeated.status_code == 200 and repeated.json()["idempotent_terminal"] is True
    assert controls == ["inspect", "inspect", "cancel", "inspect"]

    async def untouched():
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, tid)
            target = await session.get(db.BuilderSession, sid)
            assert turn.state == "cancelled" and turn.result is None and target.pending_action_id is None

    c.portal.call(untouched)


@pytest.mark.parametrize("confirmed", [False, 1, None, "true"])
def test_strict_confirmation_before_control(flow, confirmed):
    c, headers, _, _, _, _, controls, path, post, _ = flow
    assert post({"basis_digest": "f" * 64}, confirmed=confirmed).status_code == 422
    assert controls == []


@pytest.mark.parametrize("kind", ["inspect", "cancel"])
def test_unknown_never_auto_retries_or_claims_stopped(flow, kind):
    c, headers, _, _, _, state, controls, path, post, _ = flow
    preview = c.get(path, headers=headers).json()
    state["unknown"] = kind
    reply = post(preview)
    assert reply.status_code == 200, reply.text
    value = reply.json()
    assert value["status"] == "unknown" and value["runtime_state"] is None and value["eligible"] is False
    assert value["inference_physically_stopped"] is False
    assert controls.count("cancel") == (1 if kind == "cancel" else 0)


@pytest.mark.parametrize("field", ["subject", "resource", "run", "version", "input"])
def test_foreign_runtime_binding_never_cancelled(flow, field):
    c, headers, _, _, _, state, controls, path, post, _ = flow

    def mutate(value):
        if field == "subject":
            value["metadata"]["subject"] = "human:other"
        elif field == "resource":
            value["metadata"]["planner_manifest_digest"] = "e" * 64
        elif field == "run":
            value["managed_run"]["run_id"] = "run_foreign"
        elif field == "version":
            value["managed_run"]["version"] = "managed-builder-v11"
        else:
            value["metadata"]["input_digest"] = "e" * 64

    state["mutate"] = mutate
    response = c.get(path, headers=headers)
    assert response.status_code == 503
    assert controls == ["inspect"]


def test_other_identity_and_scope_override_rejected_without_control(flow):
    c, headers, _, _, _, _, controls, path, post, _ = flow
    assert c.get(path, headers=headers | {"X-Console-User": "bob"}).status_code == 403
    assert c.get(path + "?run_id=run_foreign", headers=headers).status_code == 400
    assert controls == []


def test_session_revision_and_new_pending_force_fresh_basis_but_do_not_block_stop(flow):
    c, headers, sid, _, _, _, controls, path, post, _ = flow
    old = c.get(path, headers=headers).json()

    async def change():
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderSession, sid)
            row.revision += 1
            row.pending_action_id = "f" * 32
            await session.commit()

    c.portal.call(change)
    assert post(old).status_code == 409
    fresh = c.get(path, headers=headers).json()
    assert fresh["eligible"] and fresh["basis_digest"] != old["basis_digest"]
    assert post(fresh).status_code == 200 and controls.count("cancel") == 1


@pytest.mark.parametrize("at", [2, 3])
def test_late_identity_failure_never_adopts_receipt(flow, monkeypatch, at):
    c, headers, _, _, _, _, controls, path, post, _ = flow
    preview = c.get(path, headers=headers).json()
    count = []

    async def identity(*args):
        count.append(1)
        if len(count) == at:
            raise HTTPException(403, "synthetic late revoke")

    monkeypatch.setattr(stage.conversation, "current_identity", identity)
    response = post(preview)
    assert response.status_code == 403
    assert controls.count("cancel") == (0 if at == 2 else 1)
    assert "scope" not in response.json()


def test_late_original_binding_change_stops_cancel_dispatch(flow, monkeypatch):
    c, headers, _, tid, _, _, controls, path, post, _ = flow
    preview = c.get(path, headers=headers).json()
    original = stage.client.control

    async def moved(kind, *args):
        value = await original(kind, *args)
        if kind == "inspect":
            async with db.SessionLocal() as session:
                row = await session.get(db.BuilderConversationTurn, tid)
                row.input = {**row.input, "managed_run": {**row.input["managed_run"], "definition_digest": "e" * 64}}
                await session.commit()
        return value

    monkeypatch.setattr(stage.client, "control", moved)
    response = post(preview)
    assert response.status_code == 409 and controls.count("cancel") == 0


def test_missing_confirmation_and_foreign_operator_no_control(flow):
    c, headers, _, _, rid, _, controls, path, post, _ = flow
    body = {"run_id": rid, "definition_digest": "d" * 64, "basis_digest": "f" * 64}
    assert c.post(path, headers=headers, json=body).status_code == 422
    assert c.get(path, headers=headers | {"X-Console-Tenant": "foreign"}).status_code == 403
    assert c.get(path, headers=headers | {"X-Console-Role": "USER"}).status_code == 403
    assert controls == []


def test_lost_receipt_after_effect_never_reposts_and_terminal_is_idempotent(flow):
    c, headers, _, _, _, state, controls, path, post, _ = flow
    preview = c.get(path, headers=headers).json()
    state["drop_after_cancel"] = True
    first = post(preview)
    assert first.status_code == 200 and first.json()["status"] == "unknown"
    assert state["runtime"] == "canceled" and first.json()["inference_physically_stopped"] is False
    fresh = c.get(path, headers=headers).json()
    assert not fresh["eligible"] and fresh["runtime_state"] == "canceled"
    second = post(fresh)
    assert second.status_code == 200 and second.json()["idempotent_terminal"]
    assert controls.count("cancel") == 1


def test_two_explicit_requests_only_target_original_run_without_console_writes(flow):
    import asyncio

    c, headers, _, tid, rid, _, controls, path, post, _ = flow
    preview = c.get(path, headers=headers).json()
    body = {"confirmed": True, "run_id": rid, "definition_digest": "d" * 64, "basis_digest": preview["basis_digest"]}

    async def requests():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=c.app), base_url="http://isolated") as api:
            return await asyncio.gather(api.post(path, headers=headers, json=body), api.post(path, headers=headers, json=body))

    results = c.portal.call(requests)
    assert all(x.status_code == 200 and x.json()["runtime_state"] == "canceled" for x in results)
    assert 1 <= controls.count("cancel") <= 2  # Runtime cancellation is idempotent; not an exactly-once network claim.

    async def original():
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, tid)
            assert turn.state == "cancelled" and turn.result is None

    c.portal.call(original)


@pytest.mark.parametrize("field,value", [("run_id", "run_other"), ("definition_digest", "e" * 64), ("basis_digest", "e" * 64)])
def test_caller_cannot_redirect_or_reuse_foreign_basis(flow, field, value):
    c, headers, _, _, _, _, controls, path, post, _ = flow
    preview = c.get(path, headers=headers).json()
    assert post(preview, **{field: value}).status_code == 409
    assert controls == ["inspect"]


def test_malformed_stored_run_binding_not_projected_or_dispatched(flow):
    c, headers, _, tid, _, _, controls, path, post, _ = flow

    async def corrupt():
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, tid)
            turn.input = {**turn.input, "managed_run": {**turn.input["managed_run"], "run_id": "invalid run path"}}
            await session.commit()

    c.portal.call(corrupt)
    assert c.get(path, headers=headers).status_code == 409 and controls == []
