"""Run产品化：真实签名读取边界、重放不回退和本机显式到期登记回执。"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, update
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import auth, messages, run_inspector
from runtime.state import db
from runtime.state.db import Run, RunEventRow


@pytest.fixture
def idp(monkeypatch: pytest.MonkeyPatch) -> Iterator[IdP]:
    provider = IdP()
    strict = dataclasses.replace(auth.settings, auth_required=True, jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE)
    monkeypatch.setattr(auth, "settings", strict)
    auth.set_transport_for_tests(provider.transport())
    monkeypatch.setenv("RUNTIME_LOCAL_SCHEDULES", "1")
    yield provider
    auth.set_transport_for_tests(None)


def user(idp: IdP, sub: str = "inspector-owner", tenant: str = "default", **extra: Any) -> dict[str, str]:
    return bearer(idp.token({"sub": sub, "tenant": tenant, **extra}))


@pytest.fixture
def inspector(client: Any) -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(run_inspector.router)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def records(client: Any) -> Iterator[Callable[..., str]]:
    ids = []

    def add(state: str = "completed", subject: str = "human:inspector-owner", tenant: str = "default", many: bool = False) -> str:
        rid = str(uuid.uuid4())
        ids.append(rid)

        async def insert() -> None:
            async with db.SessionLocal() as s:
                now = datetime.now(UTC)
                events = [
                    ("run.created", {"private": "not-in-diagnostic"}),
                    ("run.state_changed", {"from": "submitted", "to": "working"}),
                    ("model.response", {"text": "private-output", "usage": {"input_tokens": 2, "output_tokens": 3}}),
                    ("run.state_changed", {"from": "working", "to": state}),
                ]
                if many:
                    events = [("run.state_changed", {"from": "working", "to": "working"})] * 1001
                s.add(
                    Run(
                        run_id=rid,
                        tenant_id=tenant,
                        agent_id="inspector-agent",
                        agent_version="1",
                        model_alias="mock",
                        subject=subject,
                        state=state,
                        last_seq=len(events),
                        durable=True,
                        created_at=now - timedelta(seconds=4),
                        finished_at=now if state == "completed" else None,
                        lease_epoch=2,
                    )
                )
                for i, (kind, payload) in enumerate(events, 1):
                    s.add(RunEventRow(run_id=rid, seq=i, type=kind, payload=payload))
                await s.commit()

        client.portal.call(insert)
        return rid

    yield add

    async def cleanup() -> None:
        async with db.SessionLocal() as s:
            await s.execute(delete(RunEventRow).where(RunEventRow.run_id.in_(ids)))
            await s.execute(delete(Run).where(Run.run_id.in_(ids)))
            await s.commit()

    client.portal.call(cleanup)


def test_inspector_projects_real_path_usage_and_replay_without_payload(
    inspector: TestClient, idp: IdP, records: Callable[..., str]
) -> None:
    rid = records()
    r = inspector.get(f"/v1/runs/{rid}/inspector", headers=user(idp))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state_path"] == ["submitted", "working", "completed"]
    assert body["tokens"] == 5
    assert body["elapsed_ms"] == 4000
    assert body["mode"] == "async"
    assert body["cost"] is None
    assert body["fault_drill"]["takeover_evidence"] is True and body["fault_drill"]["kill_within_60s_verified"] is False
    assert "private" not in r.text
    assert all(not p["restorable"] for p in body["checkpoints"])
    assert r.headers["cache-control"] == "no-store"


def test_inspector_signed_identity_tenant_and_approval_minimum(inspector: TestClient, idp: IdP, records: Callable[..., str]) -> None:
    rid = records(state="auth-required")
    assert inspector.get(f"/v1/runs/{rid}/inspector").status_code == 401
    assert inspector.get(f"/v1/runs/{rid}/inspector", headers=user(idp, tenant="other")).status_code == 404
    assert inspector.get(f"/v1/runs/{rid}/inspector", headers=user(idp, sub="reviewer")).status_code == 403
    assert (
        inspector.get(f"/v1/runs/{rid}/inspector", headers=user(idp, sub="admin", realm_access={"roles": ["platform-admin"]})).status_code
        == 200
    )


def test_partial_scan_never_claims_complete_usage(inspector: TestClient, idp: IdP, records: Callable[..., str]) -> None:
    rid = records(many=True)
    b = inspector.get(f"/v1/runs/{rid}/inspector", headers=user(idp)).json()
    assert b["event_scan_complete"] is False and b["tokens"] is None
    assert len(b["checkpoints"]) <= 1000


def test_restore_refuses_historical_or_stale_checkpoint(inspector: TestClient, idp: IdP, records: Callable[..., str]) -> None:
    rid = records(state="working")
    for seq, last in [(2, 4), (4, 3)]:
        assert (
            inspector.post(
                f"/v1/runs/{rid}/restore-checkpoint", json={"checkpoint_seq": seq, "expected_last_seq": last}, headers=user(idp)
            ).status_code
            == 409
        )
    assert (
        inspector.post(
            f"/v1/runs/{rid}/restore-checkpoint",
            json={"checkpoint_seq": 4, "expected_last_seq": 4},
            headers=user(idp, sub="admin", realm_access={"roles": ["platform-admin"]}),
        ).status_code
        == 403
    )


def test_restore_delegates_only_latest_owned_checkpoint(
    inspector: TestClient, idp: IdP, records: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    rid = records(state="working")
    calls = []

    async def resume(run_id: Any, request: Any, body: Any, principal: Any) -> dict[str, str]:
        calls.append((run_id, body, principal.subject))
        return {"restored": run_id}

    monkeypatch.setattr(messages, "resume", resume)
    r = inspector.post(f"/v1/runs/{rid}/restore-checkpoint", json={"checkpoint_seq": 4, "expected_last_seq": 4}, headers=user(idp))
    assert r.status_code == 200, r.text
    assert calls == [(rid, None, "human:inspector-owner")]


@pytest.fixture
def agent(client: Any, idp: IdP) -> str:
    name = "schedule-" + uuid.uuid4().hex[:12]
    h = user(idp, sub="scheduler-admin", realm_access={"roles": ["platform-admin"]})
    assert (
        client.post(
            "/admin/agents", headers=h, json={"agent_id": name, "version": "1", "harness": "mock", "config": {"tools": ["echo"]}}
        ).status_code
        == 201
    )
    r = client.post(f"/admin/agents/{name}/versions/1/publish", headers=h, json={"eval_passed": True})
    assert r.status_code == 200, r.text
    return name


def prepare(inspector: TestClient, idp: IdP, agent: str, sub: str | None = None, seconds: int = 0, **patch: Any) -> dict[str, Any]:
    body = {
        "schedule_id": str(uuid.uuid4()),
        "agent_id": agent,
        "agent_version": "1",
        "text": "scheduled mock input",
        "due_at": (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat(),
    } | patch
    r = inspector.post("/v1/local-run-schedules", json=body, headers=user(idp, sub=sub or "scheduler-" + uuid.uuid4().hex[:8]))
    assert r.status_code == 200, r.text
    return r.json()


def receipt(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in ["fingerprint", "revision"]}


def test_schedule_disabled_and_invalid_time_have_no_implicit_execute(
    inspector: TestClient, idp: IdP, agent: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RUNTIME_LOCAL_SCHEDULES")
    assert inspector.get("/v1/local-run-schedules", headers=user(idp)).status_code == 503
    monkeypatch.setenv("RUNTIME_LOCAL_SCHEDULES", "1")
    r = inspector.post(
        "/v1/local-run-schedules",
        headers=user(idp),
        json={"schedule_id": str(uuid.uuid4()), "agent_id": agent, "agent_version": "1", "text": "x", "due_at": "2026-11-05T00:00:00"},
    )
    assert r.status_code == 422


def test_schedule_owner_isolation_due_check_and_cancel(inspector: TestClient, idp: IdP, agent: str) -> None:
    sub = "future-" + uuid.uuid4().hex[:8]
    row = prepare(inspector, idp, agent, sub, seconds=3600)
    sid = row["schedule_id"]
    h = user(idp, sub=sub)
    assert row["automatic_execution"] is False and row["run_id"] is None
    assert inspector.get(f"/v1/local-run-schedules/{sid}", headers=user(idp, sub="other")).status_code == 404
    assert inspector.post(f"/v1/local-run-schedules/{sid}/execute", headers=h, json=receipt(row)).status_code == 409
    r = inspector.post(f"/v1/local-run-schedules/{sid}/cancel", headers=h, json=receipt(row))
    assert r.status_code == 200
    assert r.json()["status"] == "CANCELLED"


def test_due_schedule_creates_one_real_run_ack_and_does_not_reexecute(inspector: TestClient, idp: IdP, agent: str, client: Any) -> None:
    sub = "execute-" + uuid.uuid4().hex[:8]
    h = user(idp, sub=sub)
    row = prepare(inspector, idp, agent, sub)
    sid = row["schedule_id"]
    r = inspector.post(f"/v1/local-run-schedules/{sid}/execute", headers=h, json=receipt(row))
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "COMMITTED" and done["run_id"]
    assert inspector.post(f"/v1/local-run-schedules/{sid}/execute", headers=h, json=receipt(done)).status_code == 409
    run = client.get("/v1/runs/" + done["run_id"], headers=h)
    assert run.status_code == 200
    assert inspector.post(f"/v1/local-run-schedules/{sid}/acknowledge", headers=h, json=receipt(done)).json()["acknowledged"] is True


def test_schedule_lost_result_keeps_unknown_lock_never_retries(
    inspector: TestClient, idp: IdP, agent: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub = "unknown-" + uuid.uuid4().hex[:8]
    h = user(idp, sub=sub)
    row = prepare(inspector, idp, agent, sub)
    calls = []

    async def fail(*_: Any) -> Any:
        calls.append(1)
        raise OSError("synthetic lost response")

    monkeypatch.setattr(messages, "create_run", fail)
    assert inspector.post(f"/v1/local-run-schedules/{row['schedule_id']}/execute", headers=h, json=receipt(row)).status_code == 502
    unknown = inspector.get(f"/v1/local-run-schedules/{row['schedule_id']}", headers=h).json()
    assert unknown["status"] == "UNKNOWN"
    assert inspector.post(f"/v1/local-run-schedules/{row['schedule_id']}/execute", headers=h, json=receipt(unknown)).status_code == 409
    assert inspector.post(f"/v1/local-run-schedules/{row['schedule_id']}/acknowledge", headers=h, json=receipt(unknown)).status_code == 409
    assert calls == [1]


def test_schedule_observes_lost_real_creation_without_repeating(
    inspector: TestClient, idp: IdP, agent: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub = "observe-" + uuid.uuid4().hex[:8]
    h = user(idp, sub=sub)
    row = prepare(inspector, idp, agent, sub)
    original = messages.create_run
    calls = []

    async def lost(*args: Any) -> Any:
        value = await original(*args)
        calls.append(value["run_id"])
        raise OSError("response lost after durable creation")

    monkeypatch.setattr(messages, "create_run", lost)
    url = f"/v1/local-run-schedules/{row['schedule_id']}"
    assert inspector.post(url + "/execute", headers=h, json=receipt(row)).status_code == 502
    unknown = inspector.get(url, headers=h).json()
    observed = inspector.post(url + "/observe", headers=h, json=receipt(unknown))
    assert observed.status_code == 200, observed.text
    done = observed.json()
    assert done["status"] == "OBSERVED" and done["run_id"] == calls[0] and done["result"]["causal_commit_proof"] is False
    assert inspector.post(url + "/acknowledge", headers=h, json=receipt(done)).json()["acknowledged"] is True
    assert len(calls) == 1


def test_schedule_snapshot_change_blocks_before_claim_or_run(inspector: TestClient, idp: IdP, agent: str, client: Any) -> None:
    sub = "changed-" + uuid.uuid4().hex[:8]
    h = user(idp, sub=sub)
    row = prepare(inspector, idp, agent, sub)

    async def change() -> None:
        async with db.SessionLocal() as session:
            await session.execute(
                update(db.AgentVersion).where(db.AgentVersion.agent_id == agent).values(system_prompt="synthetic concurrent change")
            )
            await session.commit()

    client.portal.call(change)
    url = f"/v1/local-run-schedules/{row['schedule_id']}"
    assert inspector.post(url + "/execute", headers=h, json=receipt(row)).status_code == 409
    assert inspector.get(url, headers=h).json()["status"] == "PREPARED"


def test_schedule_service_identity_is_not_a_user(inspector: TestClient, idp: IdP) -> None:
    assert (
        inspector.get(
            "/v1/local-run-schedules", headers=user(idp, client_id="service", realm_access={"roles": ["platform-admin"]})
        ).status_code
        == 403
    )


def test_restore_cannot_bypass_active_workbench_receipt(inspector: TestClient, idp: IdP, records: Callable[..., str], client: Any) -> None:
    sub = "restore-lock-" + uuid.uuid4().hex[:8]
    rid = records(state="working", subject="human:" + sub)
    h = user(idp, sub=sub)
    principal = auth.principal_from_claims({"sub": sub, "tenant": "default"})
    from runtime.api import workbench

    scope = str(workbench.binding(principal)["scope_id"])

    async def lock() -> None:
        async with db.SessionLocal() as session:
            item = await workbench.lock_scope(session, scope)
            item.active_attempt = str(uuid.uuid4())
            await session.commit()

    client.portal.call(lock)
    assert (
        inspector.post(f"/v1/runs/{rid}/restore-checkpoint", headers=h, json={"checkpoint_seq": 4, "expected_last_seq": 4}).status_code
        == 409
    )


def test_auto_jwt_horizon_and_restart_reauthorization(inspector: TestClient, idp: IdP, agent: str) -> None:
    import time

    sub = "auto-" + uuid.uuid4().hex[:8]
    headers = user(idp, sub=sub, exp=int(time.time()) + 20)
    body = dict(
        schedule_id=str(uuid.uuid4()),
        agent_id=agent,
        agent_version="1",
        text="mock",
        auto=True,
        due_at=(datetime.now(UTC) + timedelta(seconds=25)).isoformat(),
    )
    assert inspector.post("/v1/local-run-schedules", headers=headers, json=body).status_code == 422
    body["due_at"] = (datetime.now(UTC) + timedelta(seconds=10)).isoformat()
    r = inspector.post("/v1/local-run-schedules", headers=headers, json=body)
    assert r.status_code == 200, r.text
    row = r.json()
    sid = row["schedule_id"]
    assert row["automatic_execution"] and not row["requires_owner_reauthorize"]
    assert headers["Authorization"][7:] not in repr(run_inspector._auto_grants[sid])
    inspector.portal.call(run_inspector.stop_scheduler)
    row = inspector.get("/v1/local-run-schedules/" + sid, headers=headers).json()
    assert row["requires_owner_reauthorize"] and row["status"] == "PREPARED"
    r = inspector.post("/v1/local-run-schedules/" + sid + "/reauthorize", headers=headers, json=receipt(row))
    assert r.status_code == 200 and r.json()["automatic_execution"]
    assert inspector.post("/v1/local-run-schedules/" + sid + "/cancel", headers=headers, json=receipt(row)).status_code == 200
    assert sid not in run_inspector._auto_grants


def test_auto_real_jwt_scheduler_creates_once_and_requires_ack(inspector: TestClient, idp: IdP, agent: str, client: Any) -> None:
    import time

    sub = "auto-once-" + uuid.uuid4().hex[:8]
    headers = user(idp, sub=sub)
    row = prepare(inspector, idp, agent, sub, seconds=1, auto=True)
    sid = row["schedule_id"]
    inspector.portal.call(run_inspector.start_scheduler)
    try:
        for _ in range(40):
            row = inspector.get("/v1/local-run-schedules/" + sid, headers=headers).json()
            if row["status"] == "COMMITTED":
                break
            time.sleep(0.1)
        assert row["status"] == "COMMITTED", row
        assert row["run_id"] and not row["acknowledged"]
        inspector.portal.call(run_inspector.run_due_once)
        assert inspector.get("/v1/local-run-schedules/" + sid, headers=headers).json()["run_id"] == row["run_id"]
        assert client.get("/v1/runs/" + row["run_id"], headers=headers).status_code == 200
        assert inspector.post("/v1/local-run-schedules/" + sid + "/acknowledge", headers=headers, json=receipt(row)).json()["acknowledged"]
    finally:
        inspector.portal.call(run_inspector.stop_scheduler)


def test_auto_unknown_never_retries(inspector: TestClient, idp: IdP, agent: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    sub = "auto-unknown-" + uuid.uuid4().hex[:8]
    headers = user(idp, sub=sub)
    row = prepare(inspector, idp, agent, sub, seconds=1, auto=True)
    sid = row["schedule_id"]
    calls = []

    async def lost(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        raise RuntimeError("lost")

    monkeypatch.setattr(messages, "create_run", lost)
    time.sleep(1.05)
    inspector.portal.call(run_inspector.run_due_once)
    inspector.portal.call(run_inspector.run_due_once)
    row = inspector.get("/v1/local-run-schedules/" + sid, headers=headers).json()
    assert row["status"] == "UNKNOWN" and calls == [1] and not row["automatic_execution"]


def test_auto_rechecks_jwt_and_configuration_before_claim(
    inspector: TestClient, idp: IdP, agent: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    from fastapi import HTTPException

    sub = "auto-recheck-" + uuid.uuid4().hex[:8]
    headers = user(idp, sub=sub)
    row = prepare(inspector, idp, agent, sub, seconds=1, auto=True)
    sid = row["schedule_id"]
    verify = auth.verify_jwt

    async def rejected(token: str) -> Any:
        raise HTTPException(401, "expired")

    monkeypatch.setattr(auth, "verify_jwt", rejected)
    time.sleep(1.05)
    inspector.portal.call(run_inspector.run_due_once)
    monkeypatch.setattr(auth, "verify_jwt", verify)
    row = inspector.get("/v1/local-run-schedules/" + sid, headers=headers).json()
    assert row["status"] == "PREPARED" and row["requires_owner_reauthorize"] and row["run_id"] is None
    row = prepare(inspector, idp, agent, sub + "-config", seconds=1, auto=True)
    sid = row["schedule_id"]
    monkeypatch.setenv("RUNTIME_LOCAL_SCHEDULES", "0")
    time.sleep(1.05)
    inspector.portal.call(run_inspector.run_due_once)
    monkeypatch.setenv("RUNTIME_LOCAL_SCHEDULES", "1")
    row = inspector.get("/v1/local-run-schedules/" + sid, headers=user(idp, sub=sub + "-config")).json()
    assert row["status"] == "PREPARED" and row["requires_owner_reauthorize"] and row["run_id"] is None


def test_auto_actual_signed_token_expiry_never_impersonates_database_owner(inspector: TestClient, idp: IdP, agent: str) -> None:
    import time

    sub = "auto-expiry-" + uuid.uuid4().hex[:8]
    headers = user(idp, sub=sub, exp=int(time.time()) + 7)
    body = dict(
        schedule_id=str(uuid.uuid4()),
        agent_id=agent,
        agent_version="1",
        text="mock",
        auto=True,
        due_at=(datetime.now(UTC) + timedelta(seconds=1)).isoformat(),
    )
    response = inspector.post("/v1/local-run-schedules", headers=headers, json=body)
    assert response.status_code == 200, response.text
    time.sleep(7.1)
    inspector.portal.call(run_inspector.run_due_once)
    row = inspector.get("/v1/local-run-schedules/" + body["schedule_id"], headers=user(idp, sub=sub)).json()
    assert row["status"] == "PREPARED" and row["requires_owner_reauthorize"] and row["run_id"] is None


def test_auto_rechecks_published_source(inspector: TestClient, idp: IdP, agent: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    from fastapi import HTTPException

    sub = "auto-offline-" + uuid.uuid4().hex[:8]
    row = prepare(inspector, idp, agent, sub, seconds=1, auto=True)

    async def offline(*args: Any, **kwargs: Any) -> Any:
        raise HTTPException(409, "published source withdrawn")

    monkeypatch.setattr(messages, "_load_agent", offline)
    time.sleep(1.05)
    inspector.portal.call(run_inspector.run_due_once)
    row = inspector.get("/v1/local-run-schedules/" + row["schedule_id"], headers=user(idp, sub=sub)).json()
    assert row["status"] == "PREPARED" and row["requires_owner_reauthorize"] and row["run_id"] is None
