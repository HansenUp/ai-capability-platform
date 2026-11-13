"""审批预演、期限与历史：临时库及签名身份，真实事件持久化且不执行工具。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
import test_prototype_approval_inbox as inbox_fixtures
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, update

from ai_contract import RunEvent, RunEventType
from runtime.api import approval_evidence as evidence
from runtime.api import approval_inbox
from runtime.state import db
from runtime.state.db import Run, RunEventRow, WorkbenchScope
from runtime.state.eventlog import EventLog

idp = inbox_fixtures.idp
records = inbox_fixtures.records
user = inbox_fixtures.user

PHASH = "a" * 64


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(approval_inbox.router)
    app.include_router(evidence.router)
    with TestClient(app) as client:
        yield client


def event(seq: int, kind: str, **payload: Any) -> RunEvent:
    return RunEvent(run_id="test", seq=seq, type=RunEventType(kind), payload=payload)


def pending(deadline: str | None = None) -> list[RunEvent]:
    return [
        event(1, "tool.requested", call_id="call", tool="ticket.close_batch", input={"secret": "private"}),
        event(2, "tool.decision", call_id="call", decision="require_approval", params_hash=PHASH, pending_deadline=deadline),
    ]


def seed(client: Any, run_id: str, deadline: str | None = None, preview: dict[str, Any] | None = None) -> None:
    async def fill():
        async with db.SessionLocal() as s:
            await s.execute(delete(RunEventRow).where(RunEventRow.run_id == run_id))
            await s.execute(update(Run).where(Run.run_id == run_id).values(last_seq=0))
            log = EventLog(s)
            await log.append(
                run_id, RunEventType.TOOL_REQUESTED, {"call_id": "call", "tool": "ticket.close_batch", "input": {"secret": "private"}}
            )
            await log.append(
                run_id,
                RunEventType.TOOL_DECISION,
                {
                    "call_id": "call",
                    "decision": "require_approval",
                    "params_hash": PHASH,
                    "pending_deadline": deadline,
                    "impact_preview": preview,
                },
            )
            await s.commit()

    client.portal.call(fill)


def test_preview_projects_objects_counts_and_binding_without_credentials():
    value = evidence.preview_evidence(
        {
            "impact_preview": {
                "objects": [{"id": "SYNTHETIC-1", "action": "close", "token": "private"}],
                "tickets": 1,
                "notifications": 1,
                "secret": "private",
            },
            "token": "private",
        },
        supported=True,
        params_hash=PHASH,
    )
    assert value["status"] == "available" and value["object_count"] == 1
    assert value["objects"] == [{"id": "SYNTHETIC-1", "action": "close"}]
    assert value["counts"] == {"tickets": 1, "notifications": 1}
    assert value["params_hash"] == PHASH and "private" not in json.dumps(value)


@pytest.mark.parametrize(
    "raw,supported,status",
    [
        ({"error": "private exception"}, True, "unavailable"),
        ({}, False, "not_supported"),
        ({"impact_preview": {"simulation": True}}, True, "unavailable"),
        ({"objects": [{"id": "x", "action": "arbitrary"}]}, True, "unavailable"),
        (None, True, "unavailable"),
    ],
)
def test_preview_unknown_is_not_zero(raw, supported, status):
    value = evidence.preview_evidence(raw, supported=supported, params_hash=PHASH)
    assert value["status"] == status and value["object_count"] is None and value["counts"] == {} and value["objects"] == []
    assert "exception" not in json.dumps(value)


def test_preview_is_bounded_and_keeps_actual_source_count():
    value = evidence.preview_evidence(
        {"objects": [{"id": str(i), "action": "close"} for i in range(23)]}, supported=True, params_hash=PHASH
    )
    assert len(value["objects"]) == 20 and value["object_count"] == 23 and value["truncated"] is True


def test_local_wait_policy_is_explicit_default_off(monkeypatch):
    monkeypatch.delenv("RUNTIME_LOCAL_APPROVAL_WAIT_SECONDS", raising=False)
    assert evidence.local_wait_deadline() is None
    now = datetime(2026, 11, 5, tzinfo=UTC)
    monkeypatch.setenv("RUNTIME_LOCAL_APPROVAL_WAIT_SECONDS", "60")
    assert evidence.local_wait_deadline(now) == (now + timedelta(seconds=60)).isoformat()
    monkeypatch.setenv("RUNTIME_LOCAL_APPROVAL_WAIT_SECONDS", "900")
    assert evidence.local_wait_deadline(now) == (now + timedelta(seconds=900)).isoformat()
    monkeypatch.setenv("RUNTIME_LOCAL_APPROVAL_WAIT_SECONDS", "bad")
    with pytest.raises(ValueError):
        evidence.local_wait_deadline(now)


def test_deadline_uses_persisted_wait_deadline_not_approved_ttl():
    now = datetime.now(UTC)
    events = pending((now - timedelta(seconds=1)).isoformat())
    with pytest.raises(HTTPException) as caught:
        evidence.check_pending_deadline(events, [SimpleNamespace(call_id="call")], now)
    assert caught.value.status_code == 409
    evidence.check_pending_deadline(pending(), [SimpleNamespace(call_id="call")], now)
    assert evidence.pending_evidence(events, now)[0]["expired"] is True
    assert "private" not in json.dumps(evidence.pending_evidence(events, now))


def test_preview_must_match_latest_params_and_completed_call_is_removed():
    events = pending()
    events[-1].payload["impact_preview"] = {"params_hash": "wrong", "objects": [{"secret": "private"}]}
    assert evidence.pending_evidence(events)[0]["preview"]["status"] == "unavailable"
    events.append(event(3, "tool.approved", call_id="call"))
    assert evidence.pending_evidence(events) == []


def test_evidence_reads_persisted_safe_preview_and_inbox_metadata(api, client, idp, records):
    run_id = records()
    deadline = (datetime.now(UTC) + timedelta(seconds=60)).isoformat()
    preview = evidence.preview_evidence({"objects": [{"id": "SYNTHETIC-1", "action": "close"}]}, supported=True, params_hash=PHASH)
    seed(client, run_id, deadline, preview)
    response = api.get(f"/v1/approvals/{run_id}/evidence", headers=user(idp))
    assert response.status_code == 200, response.text
    assert response.json()["pending"][0]["preview"] == preview
    assert "private" not in response.text and response.headers["cache-control"] == "no-store"
    listing = api.get("/v1/approvals", headers=user(idp)).json()["items"]
    row = next(item for item in listing if item["run_id"] == run_id)
    assert row["preview_status"] == "available" and datetime.fromisoformat(row["pending_deadline"]) == datetime.fromisoformat(deadline)


def test_evidence_rejects_cross_tenant_service_and_unrelated_terminal(api, client, idp, records):
    run_id = records(tenant="foreign")
    assert api.get(f"/v1/approvals/{run_id}/evidence", headers=user(idp)).status_code == 404
    run_id = records(state="completed")
    assert api.get(f"/v1/approvals/{run_id}/evidence", headers=user(idp)).status_code == 403
    assert api.get(f"/v1/approvals/{run_id}/evidence", headers=user(idp, client_id="service")).status_code == 403


def test_explicit_expiry_fails_run_without_tool_execution_and_history_is_recoverable(api, client, idp, records):
    run_id = records()
    seed(client, run_id, (datetime.now(UTC) - timedelta(seconds=1)).isoformat())
    response = api.post(f"/v1/approvals/{run_id}/expire", headers=user(idp), json={"expected_last_seq": 2})
    assert response.status_code == 200, response.text
    assert response.json() == {"run_id": run_id, "state": "failed", "outcome": "expired"}
    assert api.post(f"/v1/approvals/{run_id}/expire", headers=user(idp), json={"expected_last_seq": 2}).status_code == 409

    def read():
        async def inner():
            async with db.SessionLocal() as s:
                return await EventLog(s).list(run_id)

        return client.portal.call(inner)

    events = read()
    assert len([e for e in events if e.type == RunEventType.TOOL_REJECTED]) == 1
    assert not any(e.type in {RunEventType.TOOL_EXECUTED, RunEventType.TOOL_EXECUTING} for e in events)
    history = api.get("/v1/approvals/history", headers=user(idp))
    assert history.status_code == 200, history.text
    row = next(item for item in history.json()["items"] if item["run_id"] == run_id)
    assert row["outcome"] == "expired" and "private" not in history.text
    assert api.get(f"/v1/approvals/{run_id}/evidence", headers=user(idp)).status_code == 200


@pytest.mark.parametrize("deadline", [None, "invalid", (datetime.now(UTC) + timedelta(hours=1)).isoformat()])
def test_expiry_without_valid_due_waiting_policy_does_not_write(api, client, idp, records, deadline):
    run_id = records()
    seed(client, run_id, deadline)
    assert api.post(f"/v1/approvals/{run_id}/expire", headers=user(idp), json={"expected_last_seq": 2}).status_code == 409
    assert api.get(f"/v1/approvals/{run_id}/evidence", headers=user(idp)).json()["last_seq"] == 2


def test_expiry_rejects_stale_seq_and_active_workbench_lock(api, client, idp, records):
    from runtime.api.auth import Principal
    from runtime.api.workbench import binding

    run_id = records()
    seed(client, run_id, (datetime.now(UTC) - timedelta(seconds=1)).isoformat())
    assert api.post(f"/v1/approvals/{run_id}/expire", headers=user(idp), json={"expected_last_seq": 1}).status_code == 409
    # Use the same signed user identity projection to find and mark its existing scope.
    principal = Principal(subject="human:reviewer", tenant_id="inbox-test", auth_method="user")
    scope_id = str(binding(principal)["scope_id"])

    async def lock():
        async with db.SessionLocal() as s:
            scope = await s.get(WorkbenchScope, scope_id)
            if scope is None:
                s.add(WorkbenchScope(scope_id=scope_id, active_attempt="pending-test"))
            else:
                scope.active_attempt = "pending-test"
            await s.commit()

    client.portal.call(lock)
    try:
        assert api.post(f"/v1/approvals/{run_id}/expire", headers=user(idp), json={"expected_last_seq": 2}).status_code == 409
    finally:

        async def unlock():
            async with db.SessionLocal() as s:
                await s.execute(update(WorkbenchScope).where(WorkbenchScope.scope_id == scope_id).values(active_attempt=None))
                await s.commit()

        client.portal.call(unlock)


def test_history_is_bounded_private_and_cursor_bound_to_identity(api, client, idp, records):
    ids = []
    for sub in ["human:reviewer", "human:other", "human:reviewer"]:
        run_id = records()
        ids.append(run_id)
        seed(client, run_id)

        async def add(run_id=run_id, sub=sub):
            async with db.SessionLocal() as s:
                await EventLog(s).append(
                    run_id,
                    RunEventType.TOOL_APPROVED,
                    {"call_id": "call", "approver": sub, "params_hash": PHASH, "comment": "private-comment"},
                )
                await s.commit()

        client.portal.call(add)
    response = api.get("/v1/approvals/history?limit=1", headers=user(idp))
    assert response.status_code == 200, response.text
    assert len(response.json()["items"]) == 1 and response.json()["next_cursor"]
    assert "private-comment" not in response.text and "params_hash" not in response.text
    second = api.get("/v1/approvals/history", params={"cursor": response.json()["next_cursor"]}, headers=user(idp)).json()
    assert len(second["items"]) == 1 and second["items"][0]["run_id"] != response.json()["items"][0]["run_id"]
    assert (
        api.get("/v1/approvals/history", params={"cursor": response.json()["next_cursor"]}, headers=user(idp, sub="other")).status_code
        == 422
    )


def test_real_mock_tool_preview_is_persisted_without_reexecuting_on_read(client):
    body = {"agent_id": "demo", "messages": [{"role": "user", "content": '!tool ticket.close_batch {"ids":["SYNTHETIC-A","SYNTHETIC-B"]}'}]}
    response = client.post("/v1/messages", json=body)
    assert response.status_code == 200, response.text
    run_id = response.headers["x-run-id"]
    events = client.get(f"/v1/runs/{run_id}/events").json()
    decided = [e for e in events if e["type"] == "tool.decision"]
    assert len(decided) == 1
    preview = decided[0]["payload"]["impact_preview"]
    assert preview["objects"] == [{"id": "SYNTHETIC-A", "action": "close"}, {"id": "SYNTHETIC-B", "action": "close"}]
    assert preview["object_count"] == 2 and decided[0]["payload"]["pending_deadline"] is None
    again = client.get(f"/v1/runs/{run_id}/events").json()
    assert again == events and not any(e["type"] == "tool.executed" for e in events)


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_actual_approval_routes_reject_expired_wait_without_writing(client, idp, records, action):
    run_id = records()
    seed(client, run_id, (datetime.now(UTC) - timedelta(seconds=1)).isoformat())
    response = client.post(f"/v1/runs/{run_id}/{action}", headers=user(idp), json={"call_id": "call", "params_hash": PHASH})
    assert response.status_code == 409, response.text
    assert "waiting deadline" in response.text

    async def read():
        async with db.SessionLocal() as session:
            return await EventLog(session).list(run_id)

    events = client.portal.call(read)
    assert len(events) == 2
    assert not any(event.type in {RunEventType.TOOL_APPROVED, RunEventType.TOOL_REJECTED, RunEventType.TOOL_EXECUTED} for event in events)


def test_unchecked_or_oversized_preview_objects_remain_unknown():
    raw = {"objects": [{"id": str(i), "action": "close"} for i in range(21)] + [{"id": "x", "action": "invalid"}]}
    value = evidence.preview_evidence(raw, supported=True, params_hash=PHASH)
    assert value["status"] == "unavailable" and value["object_count"] is None
    raw = {"objects": [{"id": "x", "action": "close"}] * 1001}
    assert evidence.preview_evidence(raw, supported=True, params_hash=PHASH)["status"] == "unavailable"
