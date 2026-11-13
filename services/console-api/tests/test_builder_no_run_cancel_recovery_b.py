"""Existing no-admission cancel exit, real Console ASGI/SQLite; no model.

A controlled descriptor transport is held until the same original Turn is
cancelled. No Runtime admission is allowed and original unknown data is retained.
"""

from copy import deepcopy
from functools import partial
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from ai_contract.builder_managed_transport import HEADER, verify_packet
from console_api import builder_conversation as conversation
from console_api import builder_human_source_reader_v1 as reader
from console_api import builder_managed_client as managed
from console_api import builder_managed_native_proof as native
from console_api import db
from console_api.auth import Operator, Role
from console_api.builder_contracts import canonical_json, payload_digest


@pytest.fixture
def original(c, monkeypatch):
    tenant, tid = "no-run-" + uuid4().hex, uuid4().hex
    headers = {
        "X-Console-User": "alice",
        "X-Console-Tenant": tenant,
        "X-Console-Role": "ADMIN",
        "X-AI-User-Token": "synthetic-owned-no-run",
    }
    response = c.post("/builder/sessions", headers=headers, json={"agent_id": "no-run-target", "version": "1"})
    assert response.status_code == 201
    sid = response.json()["session"]["id"]
    op = Operator("alice", tenant, Role.ADMIN)
    message = "Public synthetic draft request"
    body = {"request_id": uuid4().hex, "message": message, "planning_mode": "managed-runtime-v1", "expected_revision": 0}
    prior = {
        "protocol": "builder-plan-v1",
        "decision": "unavailable",
        "failure_code": "BUILDER_PLAN_UNAVAILABLE",
        "opaque_original_error": {"flag": False, "count": 1, "ratio": 1.0, "nullable": None},
    }

    async def seed():
        async with db.SessionLocal() as session:
            target = await session.get(db.BuilderSession, sid)
            target.revision = 1
            data = {**body, "baseline": None, "source_scope": reader.source_scope_for_creation(target, None, claimed_session_revision=1)}
            row = db.BuilderConversationTurn(
                id=tid,
                session_id=sid,
                tenant_id=tenant,
                user_id="alice",
                request_id=body["request_id"],
                input=data,
                input_digest=payload_digest(body),
                state="unknown",
                result=deepcopy(prior),
            )
            session.add(row)
            await session.commit()
            return deepcopy(row.input), row.input_digest

    source_input, input_digest = c.portal.call(seed)

    async def identity(token, who):
        if token != "synthetic-owned-no-run" or who != op:  # noqa: S105 - synthetic identity fixture.
            raise HTTPException(403, "Synthetic current owner denied")
        return "human:alice"

    monkeypatch.setattr(conversation.catalog, "_identity", identity)
    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME", "1")
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "f" * 64)
    path = f"/builder/sessions/{sid}/conversation/{tid}/cancel"
    controls = []

    async def forbidden_control(*args, **kwargs):
        controls.append(1)
        raise AssertionError("No managed_run exists: no Runtime cancel or inspect is permitted")

    monkeypatch.setattr(managed, "control", forbidden_control)
    return headers, sid, tid, op, body, prior, source_input, input_digest, path, controls


async def same_original(c, original):
    headers, sid, tid, _, _, prior, source_input, input_digest, _, controls = original
    async with db.SessionLocal() as session:
        row = await session.get(db.BuilderConversationTurn, tid)
        target = await session.get(db.BuilderSession, sid)
        assert row.state == "cancelled"
        assert canonical_json(row.result) == canonical_json(prior)
        assert canonical_json(row.input) == canonical_json(source_input) and row.input_digest == input_digest
        assert row.input.get("managed_run") is None
        assert target.pending_action_id is None and target.revision == 1
        assert (
            await session.scalar(select(func.count()).select_from(db.BuilderActionRecord).where(db.BuilderActionRecord.session_id == sid))
            == 0
        )
        assert (
            await session.scalar(
                select(func.count()).select_from(db.AgentVersion).where(db.AgentVersion.tenant_id == headers["X-Console-Tenant"])
            )
            == 0
        )
    assert controls == []


def test_existing_cancel_of_unknown_without_run_keeps_complete_result_and_no_runtime_control(c, original):
    headers, _, _, _, _, _, _, _, path, _ = original
    response = c.post(path, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"state": "cancelled", "inference_physically_stopped": False}
    c.portal.call(partial(same_original, c, original))
    assert c.post(path, headers=headers).status_code == 409
    c.portal.call(partial(same_original, c, original))


def test_descriptor_returns_after_same_turn_cancel_cannot_late_bind_or_admit(c, original, monkeypatch):
    headers, sid, tid, op, _, _, _, _, path, _ = original
    rpc_paths = []

    async def remote(request):
        import json

        packet = json.loads(request.content)
        verify_packet(request.headers[HEADER], packet, tenant=op.tenant, subject="human:alice", session_id=sid)
        rpc_paths.append(request.url.path)
        assert request.url.path == "/v1/builder/managed-definition", "No late managed-runs admission permitted"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=c.app), base_url="http://console") as browser:
            closed = await browser.post(path, headers=headers)
        assert closed.status_code == 200, closed.text
        return httpx.Response(
            200,
            json={
                "protocol": "managed-builder-definition-response-v1",
                "scope_id": "c" * 64,
                "tenant_id": op.tenant,
                "subject": "human:alice",
                "session_id": sid,
                "turn_id": tid,
                "definition_digest": "d" * 64,
                "agent_id": "platform-builder-synthetic",
                "version": "managed-builder-v25",
                "decision_policy": "builder-managed-staged-decision-v9",
                "harness": "managed-builder",
                "model_alias": "managed-builder-planner",
                "planner_manifest_digest": "7ce293def6629910b82019a8441580939162ce3142a7659fd999d3890e163a54",
                "planner_resource_contract_digest": "80d0b27b8b7b129a8b6075cfc5d5be954c760d6b8dd460c2574cd23aba4872c1",
                **native.PROFILES["managed-builder-v25"]["pins"],
            },
        )

    monkeypatch.setattr(managed, "_transport", httpx.MockTransport(remote))

    async def attempt():
        with pytest.raises(ValueError):
            await managed.plan(
                sid,
                tid,
                {"message": "Public synthetic draft request", "history": [], "baseline": None, "capabilities": None},
                None,
                "synthetic-owned-no-run",
                op,
            )
        await same_original(c, original)

    c.portal.call(attempt)
    assert rpc_paths == ["/v1/builder/managed-definition"]


def test_late_proposal_finalize_after_no_run_cancel_is_readonly(c, original):
    headers, sid, tid, op, body, _, _, _, path, _ = original
    assert c.post(path, headers=headers).status_code == 200
    result = {
        "protocol": "builder-plan-v1",
        "decision": "propose",
        "question": None,
        "draft": {
            "system_prompt": "Late candidate must never write",
            "model_alias": "default-chat",
            "harness": None,
            "config": {"tools": []},
        },
    }
    outcome = c.portal.call(
        partial(
            conversation.finalize, sid, tid, conversation.TurnInput.model_validate(body), "synthetic-owned-no-run", op, result, "completed"
        )
    )
    assert outcome["replayed"] is True and outcome["turn"]["state"] == "cancelled"
    c.portal.call(partial(same_original, c, original))
