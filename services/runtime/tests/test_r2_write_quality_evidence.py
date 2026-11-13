"""Actual HTTP approval/broker provenance, distinct replay and tampering rejection."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from test_r2_draft_debug import body, debug_client, evidence, headers  # noqa: F401
from test_r2_governed_draft_security import governed  # noqa: F401

from runtime.api import auth
from runtime.execution import draft_tools
from runtime.quality import common
from runtime.quality import write_evidence as quality
from runtime.state import db
from runtime.state.eventlog import EventLog


def start_write(governed):  # noqa: F811
    http, provider, client, executions = governed
    request = body(execution_mode="local_real", mock_override=False)
    request["snapshot"]["config"] = {
        "tools": [draft_tools.TOOL],
        "draft_tools": {"policy": draft_tools.POLICY},
        "quality_governed": {"policy": "local-governed-replay-v1"},
    }
    request["text"] = '!tool ticket.close_batch {"ids":["T-SYNTHETIC-C"]}'
    request = body(**request)
    owner = headers(provider)
    prepared = http.post("/v1/draft-debug/attempts", headers=owner, json=request)
    assert prepared.status_code == 200, prepared.text
    row = prepared.json()
    path = "/v1/draft-debug/attempts/" + row["attempt_id"]
    response = http.post(path + "/execute", headers=owner, json=evidence(row))
    assert response.status_code == 200, response.text
    row = response.json()
    assert row["result"]["run_state"] == "auth-required", row
    run_id = row["result"]["run_id"]
    ack = http.post(path + "/acknowledge", headers=owner, json=evidence(row))
    assert ack.status_code == 200, ack.text
    return run_id, owner, headers(provider, "bob")


def finish(governed, run_id, owner, bob):  # noqa: F811
    client = governed[2]
    records = client.get(f"/v1/runs/{run_id}/events", headers=owner).json()
    call = next(event["payload"] for event in records if event["type"] == "tool.decision")
    approved = client.post(
        f"/v1/runs/{run_id}/approve", headers=bob, json={"call_id": call["call_id"], "params_hash": call["params_hash"], "ttl_seconds": 60}
    )
    assert approved.status_code == 200, approved.text
    resumed = client.post(f"/v1/runs/{run_id}/resume", headers=owner)
    assert resumed.status_code == 200, resumed.text


def inspect(governed, run_id, owner, mutate=None, revision=None):  # noqa: F811
    client = governed[2]

    async def check():
        token = owner["Authorization"].removeprefix("Bearer ")
        principal = replace(auth.principal_from_claims(await auth.verify_jwt(token)), token=token)
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, run_id)
            agent = await common.authorize_run_agent(session, principal, run)
            if revision is not None:
                agent.revision = revision
            records = await EventLog(session).list(run_id)
            if mutate:
                mutate(records)
            return await quality.validate_run(session, agent, principal, records)

    return client.portal.call(check)


def test_actual_source_and_distinct_new_run_both_need_new_approval(governed, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RUNTIME_GOVERNED_QUALITY", "1")
    run_id, owner, bob = start_write(governed)
    with pytest.raises(HTTPException):
        inspect(governed, run_id, owner)
    assert len(governed[3]) == 0
    finish(governed, run_id, owner, bob)
    source = inspect(governed, run_id, owner, revision=9)
    assert source["fresh_approval_verified"] is True and source["approval_required"] is True
    second, owner, bob = start_write(governed)
    assert len(governed[3]) == 1  # original approval cannot execute the child
    with pytest.raises(HTTPException):
        inspect(governed, second, owner)
    finish(governed, second, owner, bob)
    child = inspect(governed, second, owner, revision=10)
    quality.distinct_replay(source, child)
    assert len(governed[3]) == 2 and source["operation_id"] != child["operation_id"]
    with pytest.raises(HTTPException):
        quality.distinct_replay(source, source)


@pytest.mark.parametrize("mutation", ["self_approve", "expiry", "params", "risk", "reconciled", "operation", "output", "taint"])
def test_approval_or_operation_tampering_cannot_become_quality(governed, monkeypatch, mutation):  # noqa: F811
    monkeypatch.setenv("RUNTIME_GOVERNED_QUALITY", "1")
    run_id, owner, bob = start_write(governed)
    finish(governed, run_id, owner, bob)

    def mutate(records):
        def payload(kind):
            return next(event.payload for event in records if event.type == kind)

        if mutation == "self_approve":
            payload("tool.approved")["approver"] = "human:debug-user"
        elif mutation == "expiry":
            payload("tool.approved")["expires_at"] = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        elif mutation == "params":
            payload("tool.approved")["params_hash"] = "wrong"
        elif mutation == "risk":
            payload("tool.requested")["risk_level"] = "read"
        elif mutation == "reconciled":
            payload("tool.executed")["reconciled"] = "done"
        elif mutation == "operation":
            payload("tool.executing")["operation_id"] = "another-run"
        elif mutation == "output":
            payload("tool.result")["output"] = {"sent": True}
        else:
            payload("model.response")["taint"] = ["confidential"]

    with pytest.raises(HTTPException):
        inspect(governed, run_id, owner, mutate)


def test_legacy_write_profile_is_not_quality_opt_in(governed, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RUNTIME_GOVERNED_QUALITY", "1")
    agent = db.AgentVersion(config={"draft_tools": {"policy": draft_tools.POLICY}})
    assert not quality.enabled(agent) and not quality.bounded(agent)
    agent.config = deepcopy(agent.config) | {"quality_governed": {"policy": "skip-approval"}}
    with pytest.raises(HTTPException):
        quality.bounded(agent)


@pytest.mark.parametrize("mutation", ["owner_revoke", "approver_revoke", "operation_state", "policy_deny"])
def test_current_permission_or_operation_change_invalidates_source(governed, monkeypatch, mutation):  # noqa: F811
    import httpx
    from test_r2_governed_draft_security import visibility

    from runtime.guard import gate

    monkeypatch.setenv("RUNTIME_GOVERNED_QUALITY", "1")
    run_id, owner, bob = start_write(governed)
    finish(governed, run_id, owner, bob)
    metadata = inspect(governed, run_id, owner)
    client = governed[2]
    if mutation == "operation_state":

        async def change():
            async with db.SessionLocal() as session:
                operation = await session.get(db.ToolOperation, metadata["operation_id"])
                operation.status = "unknown"
                await session.commit()

        client.portal.call(change)
    elif mutation in {"owner_revoke", "approver_revoke"}:

        async def agent_id():
            async with db.SessionLocal() as session:
                return (await session.get(db.Run, run_id)).agent_id

        visibility(client, client.portal.call(agent_id), ["bob"] if mutation == "owner_revoke" else ["debug-user"])
    else:
        monkeypatch.setattr(
            gate,
            "_policy_transport",
            httpx.MockTransport(
                lambda _: httpx.Response(
                    200,
                    json={
                        "engine": "test",
                        "policy_version": "changed",
                        "results": [{"decision": "deny", "policy_ids": ["revoked"]}],
                    },
                )
            ),
        )
    with pytest.raises(HTTPException):
        inspect(governed, run_id, owner)


def test_service_recheck_uses_authoritative_identity_without_minting_user(governed, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RUNTIME_GOVERNED_QUALITY", "1")
    run_id, owner, bob = start_write(governed)
    finish(governed, run_id, owner, bob)
    metadata = inspect(governed, run_id, owner)
    client = governed[2]

    async def check():
        from sqlalchemy import select

        from runtime.draft_execution import agent_from_attempt

        async with db.SessionLocal() as session:
            row = await session.scalar(select(db.DebugAttempt).where(db.DebugAttempt.result["run_id"].as_string() == run_id))
            agent = agent_from_attempt(row)

        async def no_jwt(*_):
            raise AssertionError("service checks must not fabricate or verify an owner JWT")

        monkeypatch.setattr(auth, "verify_jwt", no_jwt)
        original = quality.gate.evaluate
        seen = []

        async def actual_parameters(ctx, tool, arguments, call_id):
            seen.append(arguments)
            return await original(ctx, tool, arguments, call_id)

        monkeypatch.setattr(quality.gate, "evaluate", actual_parameters)
        await quality.recheck(agent, None, metadata, tenant_id=agent.tenant_id, subject="human:debug-user")
        assert seen == [{"ids": ["T-SYNTHETIC-C"]}]
        with pytest.raises(HTTPException):
            await quality.recheck(agent, None, metadata, tenant_id="foreign", subject="human:debug-user")

    client.portal.call(check)
