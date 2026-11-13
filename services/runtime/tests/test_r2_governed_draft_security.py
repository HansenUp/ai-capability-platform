"""Independent HTTP/security checks for governed private draft execution.

Only synthetic identity, policy transport and local tool effects are fixtures;
private snapshot resolution, broker, event log, Run APIs and leases are real.
"""
from __future__ import annotations

from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, update
from test_r2_draft_debug import body, debug_client, evidence, headers  # noqa: F401

from ai_contract import RunEventType
from runtime.api import agent_access
from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.execution import draft_lifecycle, draft_tools, local_generation
from runtime.harness import registry
from runtime.harness.mock import MockHarness
from runtime.loop import toolbroker
from runtime.state import db
from runtime.state.eventlog import EventLog


@pytest.fixture
def governed(debug_client, client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    monkeypatch.setenv("RUNTIME_DRAFT_INTERACTIVE", "1")
    monkeypatch.setenv("RUNTIME_DRAFT_WRITE", "1")
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
    monkeypatch.setattr(registry, "get", lambda *_: MockHarness())
    monkeypatch.setattr(draft_tools, "settings", replace(draft_tools.settings, tool_dispatch="local"))
    monkeypatch.setattr(toolbroker, "settings", replace(toolbroker.settings, tool_dispatch="local", tool_result_offload_tokens=8000))
    monkeypatch.setitem(LOCAL_TOOLS, draft_tools.TOOL, LOCAL_TOOLS[draft_tools.TOOL].model_copy(update={"data_class": "public"}))
    executions = []
    original = toolbroker._dev_execute

    async def tracked(tool, value, dry_run=False):
        if not dry_run:
            executions.append((tool.name, value))
        return await original(tool, value, dry_run)

    monkeypatch.setattr(toolbroker, "_dev_execute", tracked)
    yield (*debug_client, client, executions)

    async def clean():
        async with db.SessionLocal() as session:
            attempts = list((await session.scalars(select(db.WorkbenchAttempt).where(
                db.WorkbenchAttempt.run_id.in_(select(db.Run.run_id).where(
                    db.Run.tenant_id == "debug-tenant", db.Run.agent_id.startswith("g-security-"),
                )),
            ))).all())
            for attempt in attempts:
                await session.execute(update(db.WorkbenchScope).where(
                    db.WorkbenchScope.active_attempt == attempt.attempt_id,
                ).values(active_attempt=None))
                await session.delete(attempt)
            await session.execute(delete(agent_access.AgentAccess).where(agent_access.AgentAccess.tenant_id == "debug-tenant"))
            await session.commit()

    client.portal.call(clean)


def start(governed, *, write=False):
    http, provider, client, executions = governed
    config = {"tools": [draft_tools.TOOL], "draft_tools": {"policy": draft_tools.POLICY}} if write else {
        "tools": [], "user_input": True, "draft_lifecycle": {"policy": draft_lifecycle.POLICY},
    }
    request = body(execution_mode="local_real", mock_override=False)
    request["snapshot"] = request["snapshot"] | {"agent_id": "g-security-" + uuid4().hex[:12], "config": config}
    request["text"] = ('!tool ticket.close_batch {"ids":["T-SYNTHETIC-G"]}' if write else
                       '!tool request_user_input {"prompt":"Synthetic answer?","schema":{"type":"string"}}')
    request = body(**request)
    owner = headers(provider)
    prepared = http.post("/v1/draft-debug/attempts", headers=owner, json=request)
    assert prepared.status_code == 200, prepared.text
    row = prepared.json()
    path = "/v1/draft-debug/attempts/" + row["attempt_id"]
    result = http.post(path + "/execute", headers=owner, json=evidence(row))
    assert result.status_code == 200, result.text
    row = result.json()
    assert row["status"] == "COMMITTED", row
    assert row["result"]["run_state"] == ("auth-required" if write else "input-required"), row
    ack = http.post(path + "/acknowledge", headers=owner, json=evidence(row))
    assert ack.status_code == 200, ack.text
    run_id = row["result"]["run_id"]
    return ack.json(), run_id, owner, headers(provider, "bob")


def events(client, run_id, owner):
    response = client.get(f"/v1/runs/{run_id}/events", headers=owner)
    assert response.status_code == 200, response.text
    return response.json()


def pending_call(client, run_id, owner, event_type):
    return next(item["payload"] for item in events(client, run_id, owner) if item["type"] == event_type)


def visibility(client, agent_id, identities):
    async def change():
        async with db.SessionLocal() as session:
            row = await session.scalar(select(agent_access.AgentAccess).where(
                agent_access.AgentAccess.tenant_id == "debug-tenant", agent_access.AgentAccess.agent_id == agent_id,
            ))
            if row is None:
                row = agent_access.AgentAccess(tenant_id="debug-tenant", agent_id=agent_id)
                session.add(row)
            row.allowlist, row.groups, row.roles = identities, [], []
            await session.commit()
    client.portal.call(change)


def test_actual_http_interactive_resume_uses_private_snapshot_not_same_named_formal(governed):
    _, _, client, _ = governed
    row, run_id, owner, _ = start(governed)
    pending = pending_call(client, run_id, owner, "input.requested")

    async def collide():
        async with db.SessionLocal() as session:
            session.add(db.AgentVersion(tenant_id="debug-tenant", agent_id=row["source_agent"], version=row["source_version"],
                                       status="published", harness="mock", model_alias="mock", system_prompt="FORMAL DIFFERENT",
                                       config={"tools": ["mail.send"], "hooks": [{"point": "post_tool", "name": "redact_pii",
                                           "params": {"data_class": "confidential"}}]}, rollout_percent=100))
            await session.commit()
    client.portal.call(collide)
    answered = client.post(f"/v1/runs/{run_id}/input", headers=owner,
                           json={"kind": "answer", "call_id": pending["call_id"], "value": "private-answer"})
    assert answered.status_code == 200, answered.text
    resumed = client.post(f"/v1/runs/{run_id}/resume", headers=owner)
    assert resumed.status_code == 200, resumed.text
    final = client.get(f"/v1/runs/{run_id}", headers=owner)
    assert final.status_code == 200 and final.json()["state"] == "completed", final.text
    trace = events(client, run_id, owner)
    assembled = [item["payload"] for item in trace if item["type"] == "context.assembled"]
    assert assembled and all("mail.send" not in item.get("tools", []) for item in assembled)
    assert sum(item["type"] == "input.provided" for item in trace) == 1
    provided_result = next(item["payload"] for item in trace if item["type"] == "tool.result")
    assert provided_result.get("data_class") == "internal" and not provided_result.get("hooks"), provided_result
    assert client.post(f"/v1/runs/{run_id}/resume", headers=owner).status_code == 409


def test_actual_http_revoked_owner_cannot_answer_or_read_but_receipt_can_be_acknowledged(governed):
    http, _, client, _ = governed
    row, run_id, owner, _ = start(governed)
    pending = pending_call(client, run_id, owner, "input.requested")
    visibility(client, row["source_agent"], ["human:bob"])
    response = client.post(f"/v1/runs/{run_id}/input", headers=owner,
                           json={"kind": "answer", "call_id": pending["call_id"], "value": "must-not-write"})
    assert response.status_code == 404, response.text
    for suffix in ("", "/events", "/stream"):
        denied = client.get(f"/v1/runs/{run_id}" + suffix, headers=owner)
        assert denied.status_code == 404, (suffix, denied.text)
    receipt = http.get("/v1/draft-debug/attempts/" + row["attempt_id"], headers=owner)
    assert receipt.status_code == 200 and receipt.json()["result"]["content_available"] is False

    async def check():
        async with db.SessionLocal() as session:
            trace = await EventLog(session).list(run_id)
            assert not any(item.type == RunEventType.INPUT_PROVIDED for item in trace)
    client.portal.call(check)


def test_actual_http_approver_only_receives_approval_projection_before_and_after_decision(governed):
    _, _, client, executions = governed
    _, run_id, owner, approver = start(governed, write=True)
    trace = events(client, run_id, approver)
    assert trace and all(item["type"] not in {"model.request", "model.response", "context.assembled"} for item in trace)
    pending = next(item["payload"] for item in trace if item["type"] == "tool.decision")
    assert executions == []
    approved = client.post(f"/v1/runs/{run_id}/approve", headers=approver,
                           json={"call_id": pending["call_id"], "params_hash": pending["params_hash"]})
    assert approved.status_code == 200, approved.text
    assert executions == []
    assert client.post(f"/v1/runs/{run_id}/resume", headers=approver).status_code == 403
    resumed = client.post(f"/v1/runs/{run_id}/resume", headers=owner)
    assert resumed.status_code == 200, resumed.text
    assert len(executions) == 1
    after = events(client, run_id, approver)
    assert all(item["type"] not in {"model.request", "model.response", "context.assembled", "tool.result"} for item in after)
    assert client.post(f"/v1/runs/{run_id}/resume", headers=owner).status_code == 409
    assert len(executions) == 1


def test_actual_http_revoked_owner_prevents_other_human_approval(governed):
    _, _, client, executions = governed
    row, run_id, owner, approver = start(governed, write=True)
    pending = pending_call(client, run_id, owner, "tool.decision")
    visibility(client, row["source_agent"], ["human:bob"])
    denied = client.post(f"/v1/runs/{run_id}/approve", headers=approver,
                         json={"call_id": pending["call_id"], "params_hash": pending["params_hash"]})
    assert denied.status_code == 404, denied.text
    assert executions == []


def test_actual_http_revoked_approver_prevents_decision(governed):
    _, _, client, executions = governed
    row, run_id, owner, approver = start(governed, write=True)
    pending = pending_call(client, run_id, owner, "tool.decision")
    visibility(client, row["source_agent"], ["human:debug-user"])
    denied = client.post(f"/v1/runs/{run_id}/approve", headers=approver,
                         json={"call_id": pending["call_id"], "params_hash": pending["params_hash"]})
    assert denied.status_code == 404, denied.text
    assert executions == []


@pytest.mark.parametrize("field", ["rollout", "snapshot_digest", "input"])
def test_actual_http_tampered_private_binding_never_resumes(governed, field):
    _, _, client, _ = governed
    row, run_id, owner, _ = start(governed)
    pending = pending_call(client, run_id, owner, "input.requested")
    assert client.post(f"/v1/runs/{run_id}/input", headers=owner,
                       json={"kind": "answer", "call_id": pending["call_id"], "value": "synthetic"}).status_code == 200

    async def mutate():
        async with db.SessionLocal() as session:
            if field == "rollout":
                first = await session.get(db.RunEventRow, (run_id, 1))
                first.payload = first.payload | {"rollout": "formal"}
            elif field == "snapshot_digest":
                attempt = await session.get(db.DebugAttempt, row["attempt_id"])
                attempt.result = attempt.result | {"snapshot_digest": "0" * 64}
            else:
                initial = await session.get(db.RunInput, run_id)
                initial.messages = [{"role": "user", "content": "forged"}]
            await session.commit()
    client.portal.call(mutate)
    response = client.post(f"/v1/runs/{run_id}/resume", headers=owner)
    assert response.status_code == 409, response.text


def test_standalone_generation_explicit_null_or_mixed_profiles_never_fall_back(monkeypatch):
    monkeypatch.setenv("RUNTIME_LOCAL_GENERATION", "1")
    for config in ({"local_generation": None}, {"local_generation": {}}, {
        "local_generation": {"policy": local_generation.POLICY, "model_digest": "0" * 64}, "synthetic_rag": None,
    }):
        agent = db.AgentVersion(agent_id="g", tenant_id="default", version="1", harness="mock", config={"tools": [], **config})
        with pytest.raises(local_generation.LocalGenerationError):
            local_generation.validate(agent)


def test_revoked_owner_cannot_use_workbench_answer_as_alternate_input_path(governed):
    _, _, client, _ = governed
    row, run_id, owner, _ = start(governed)
    pending = pending_call(client, run_id, owner, "input.requested")
    visibility(client, row["source_agent"], ["human:bob"])
    response = client.post("/v1/workbench/attempts", headers=owner, json={
        "attempt_id": str(uuid4()), "run_id": run_id, "action": "answer", "call_id": pending["call_id"], "value": "must-not-write",
    })
    assert response.status_code == 404, response.text


def test_unknown_write_never_automatically_retries_and_explicit_skip_has_no_second_effect(governed, monkeypatch):
    _, _, client, executions = governed
    _, run_id, owner, approver = start(governed, write=True)
    pending = pending_call(client, run_id, owner, "tool.decision")
    approved = client.post(f"/v1/runs/{run_id}/approve", headers=approver,
                           json={"call_id": pending["call_id"], "params_hash": pending["params_hash"]})
    assert approved.status_code == 200, approved.text
    original = toolbroker._dev_execute

    async def uncertain(tool, value, dry_run=False):
        result = await original(tool, value, dry_run)
        if not dry_run:
            raise TimeoutError("synthetic unknown after one local effect")
        return result

    monkeypatch.setattr(toolbroker, "_dev_execute", uncertain)
    first = client.post(f"/v1/runs/{run_id}/resume", headers=owner)
    assert first.status_code == 200, first.text
    assert len(executions) == 1
    state = client.get(f"/v1/runs/{run_id}", headers=owner)
    assert state.status_code == 200 and state.json()["state"] == "input-required", state.text
    assert client.post(f"/v1/runs/{run_id}/resume", headers=owner).status_code == 409
    assert len(executions) == 1
    reconciled = client.post(f"/v1/runs/{run_id}/input", headers=owner, json={
        "kind": "reconcile", "call_id": pending["call_id"], "action": "skip",
    })
    assert reconciled.status_code == 200, reconciled.text
    resumed = client.post(f"/v1/runs/{run_id}/resume", headers=owner)
    assert resumed.status_code == 200, resumed.text
    assert len(executions) == 1
    final = client.get(f"/v1/runs/{run_id}", headers=owner)
    assert final.status_code == 200 and final.json()["state"] == "completed", final.text


def test_owner_revocation_after_approval_still_prevents_dispatch(governed):
    _, _, client, executions = governed
    row, run_id, owner, approver = start(governed, write=True)
    pending = pending_call(client, run_id, owner, "tool.decision")
    assert client.post(f"/v1/runs/{run_id}/approve", headers=approver, json={
        "call_id": pending["call_id"], "params_hash": pending["params_hash"],
    }).status_code == 200
    visibility(client, row["source_agent"], ["human:bob"])
    denied = client.post(f"/v1/runs/{run_id}/resume", headers=owner)
    assert denied.status_code == 404, denied.text
    assert executions == []


def test_workbench_prepared_before_revocation_cannot_commit_answer_after_revocation(governed):
    _, _, client, _ = governed
    row, run_id, owner, _ = start(governed)
    pending = pending_call(client, run_id, owner, "input.requested")
    attempt_id = str(uuid4())
    prepared = client.post("/v1/workbench/attempts", headers=owner, json={
        "attempt_id": attempt_id, "run_id": run_id, "action": "answer", "call_id": pending["call_id"], "value": "held-answer",
    })
    assert prepared.status_code == 200, prepared.text
    receipt = prepared.json()
    visibility(client, row["source_agent"], ["human:bob"])
    rejected = client.post(f"/v1/workbench/attempts/{attempt_id}/execute", headers=owner, json={
        "fingerprint": receipt["fingerprint"], "revision": receipt["revision"], "value": "held-answer",
    })
    assert rejected.status_code in {200, 404}, rejected.text
    if rejected.status_code == 200:
        assert rejected.json()["status"] == "REJECTED_NO_EFFECT", rejected.text

    async def check():
        async with db.SessionLocal() as session:
            trace = await EventLog(session).list(run_id)
            assert not any(item.type == RunEventType.INPUT_PROVIDED for item in trace)
            assert (await session.get(db.Run, run_id)).state == "input-required"
    client.portal.call(check)
