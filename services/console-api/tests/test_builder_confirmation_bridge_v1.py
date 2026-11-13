"""Local ASGI signed callback tests; not a real Runtime/model execution."""

import httpx
import pytest
from fastapi import FastAPI
from test_builder_confirmation_observation_v1 import ledger  # noqa: F401 - pytest fixture

from ai_contract.builder_managed_transport import HEADER, sign_packet, verify_packet
from console_api import builder_confirmation_bridge_v1 as bridge
from console_api import builder_confirmation_observation_v1 as observation
from console_api.builder_contracts import payload_digest

SID = "1" * 32
TID = "2" * 32
CHILD = "run_" + "d" * 20
PARENT = "run_" + "a" * 20


def body():
    return {"child_run_id": CHILD, "parent_run_id": PARENT, "action_id": "action",
            "payload_digest": "b" * 64, "candidate_digest": "c" * 64, "agent_id": "target", "version": "1"}


def headers(data, *, user="alice", tenant="test", packet=None):
    packet = packet or bridge.request_packet(SID, TID, bridge.ObservationRequest.model_validate(data), operator_role="ADMIN")
    return {"X-Console-User": user, "X-Console-Tenant": tenant, "X-Console-Role": "ADMIN",
            HEADER: sign_packet(packet, tenant="test", subject="human:alice", session_id=SID)}


@pytest.fixture
async def client(monkeypatch):
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "00" * 32)
    calls = []
    async def observe(sid, aid, tid, *, request, op, expected_payload_digest, expected_parent_run_id):
        calls.append((sid, aid, tid))
        core = {"protocol": observation.PROTOCOL, "tenant_id": op.tenant, "user_id": op.user,
            "session_id": sid, "turn_id": tid, "parent_run_id": expected_parent_run_id,
            "action_id": aid, "payload_digest": expected_payload_digest, "candidate_digest": "c" * 64,
            "agent_id": "target", "version": "1", "state": "completed", "saved_revision": 1,
            "authorizes_actions": False, "executes_actions": False, "requires_resource_reauthorization": True}
        return {**core, "observation_digest": payload_digest(core)}
    monkeypatch.setattr(observation, "observe", observe)
    app = FastAPI()
    app.include_router(bridge.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic") as c:
        yield c, calls


async def test_signed_request_and_purpose_separated_response(client):
    c, calls = client
    data = body()
    r = await c.post(f"/builder/sessions/{SID}/confirmation-observation/{TID}", json=data, headers=headers(data))
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    value = r.json()
    verify_packet(r.headers[HEADER], value, tenant="test", subject="human:alice", session_id=SID)
    assert value["binding"] == data and value["observation"]["authorizes_actions"] is False
    assert calls == [(SID, "action", TID)]


@pytest.mark.parametrize("mutation", ["missing", "direction", "purpose", "child", "parent", "action", "candidate",
    "user", "tenant", "role", "query", "duplicate", "origin_verified"])
async def test_wrong_origin_and_changed_scope_rejected_before_observation(client, mutation):
    c, calls = client
    data = body()
    h = headers(data)
    url = f"/builder/sessions/{SID}/confirmation-observation/{TID}"
    if mutation == "missing":
        h.pop(HEADER)
    elif mutation in {"direction", "purpose"}:
        packet = bridge.request_packet(SID, TID, bridge.ObservationRequest.model_validate(data), operator_role="ADMIN")
        packet[mutation] = "other"
        h = headers(data, packet=packet)
    elif mutation in {"child", "parent", "action", "candidate"}:
        key = {"child": "child_run_id", "parent": "parent_run_id", "action": "action_id", "candidate": "candidate_digest"}[mutation]
        data[key] = "run_" + "e" * 20 if key.endswith("run_id") else "e" * 64
    elif mutation == "user":
        h["X-Console-User"] = "bob"
    elif mutation == "tenant":
        h["X-Console-Tenant"] = "other"
    elif mutation == "role":
        h["X-Console-Role"] = "TENANT_ADMIN"
    elif mutation == "query":
        url += "?origin_verified=true"
    elif mutation == "duplicate":
        h = list(h.items()) + [(HEADER, h[HEADER])]
    else:
        data["origin_verified"] = True
    r = await c.post(url, json=data, headers=h)
    assert r.status_code in {400, 403, 422} and not calls


async def test_response_proof_is_not_valid_request_proof(client):
    c, calls = client
    data = body()
    r = await c.post(f"/builder/sessions/{SID}/confirmation-observation/{TID}", json=data, headers=headers(data))
    h = headers(data)
    h[HEADER] = r.headers[HEADER]
    replay = await c.post(f"/builder/sessions/{SID}/confirmation-observation/{TID}", json=data, headers=h)
    assert replay.status_code == 403 and len(calls) == 1


async def test_signed_wrong_candidate_cannot_disclose_other_candidate(client):
    c, calls = client
    data = body()
    data["candidate_digest"] = "e" * 64
    r = await c.post(f"/builder/sessions/{SID}/confirmation-observation/{TID}", json=data, headers=headers(data))
    assert r.status_code == 409 and HEADER not in r.headers


async def test_signed_local_asgi_callback_reads_actual_owned_ledger_and_runtime_verifies_response(ledger, monkeypatch):  # noqa: F811
    from console_api import db
    from runtime.execution.builder_confirmation_result_v1 import consume_signed_response
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "00" * 32)
    monkeypatch.setattr(observation.db, "SessionLocal", ledger.factory)
    async with ledger.factory() as s:
        owner = await s.get(db.BuilderSession, "s")
        action = await s.get(db.BuilderActionRecord, "a")
        turn = await s.get(db.BuilderConversationTurn, "t")
        owner.id = SID
        action.session_id = SID
        action.request_id = "conversation-" + TID
        action.payload = {**action.payload, "call": {**action.payload["call"], "request_id": action.request_id}}
        action.payload_digest = payload_digest(action.payload)
        turn.id = TID
        turn.session_id = SID
        turn.result = {"proposal_action_id": "a"}
        await s.commit()
        data = {**body(), "action_id": "a", "payload_digest": action.payload_digest,
                "candidate_digest": payload_digest(action.payload["call"]["arguments"])}
    app = FastAPI()
    app.include_router(bridge.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic") as c:
        response = await c.post(f"/builder/sessions/{SID}/confirmation-observation/{TID}", json=data, headers=headers(data))
    assert response.status_code == 200
    expected = {"tenant_id": "test", "user_id": "alice", "session_id": SID, "turn_id": TID,
                **{k: data[k] for k in ("parent_run_id", "action_id", "payload_digest", "candidate_digest", "agent_id", "version")}}
    result = consume_signed_response(response.json(), proof=response.headers[HEADER], expected=expected,
                                     current_run_id=CHILD, operator_role="ADMIN")
    assert result["saved_revision"] == 1 and result["same_run_resume"] is False
    async with ledger.factory() as s:
        assert (await s.get(db.BuilderActionRecord, "a")).state == "completed"
