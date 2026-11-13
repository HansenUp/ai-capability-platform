"""Real event replay/lease lifecycle for owner-bound unpublished draft snapshots."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP

from ai_contract import DoneEvent, RunEventType
from runtime import draft_execution
from runtime.api import auth, messages, workbench
from runtime.api.auth import Principal
from runtime.execution import draft_lifecycle as lifecycle
from runtime.loop import runner, user_input
from runtime.quality import common
from runtime.run import invariant
from runtime.state import db
from runtime.state.eventlog import EventLog
from runtime.worker import lease


@pytest.fixture
def owner(client, monkeypatch):
    provider = IdP()
    tenant = "draft-interactive-" + uuid4().hex[:12]
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    monkeypatch.setenv("RUNTIME_DRAFT_INTERACTIVE", "1")
    monkeypatch.setenv("RUNTIME_DRAFT_DEBUG", "1")
    monkeypatch.setenv("DRAFT_DEBUG_CONSOLE_SECRET", "synthetic-lifecycle-test-key-32bytes-only")
    monkeypatch.setattr(
        auth,
        "settings",
        replace(auth.settings, runtime_env="dev", auth_required=True, jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE),
    )
    monkeypatch.setattr(auth, "_transport_for_tests", provider.transport())
    monkeypatch.setattr(auth, "_jwks", None)
    token = provider.token({"sub": "alice", "tenant": tenant})
    return Principal(subject="human:alice", tenant_id=tenant, auth_method="user", token=token)


async def _seed(owner: Principal, *, explicit: bool = True) -> tuple[db.DebugAttempt, str]:
    """Fixture reservation only; all state progression below uses real Run APIs."""
    snapshot = {
        "agent_id": "interactive-" + uuid4().hex[:12],
        "version": "unpublished",
        "system_prompt": "Synthetic local interaction",
        "model_alias": "mock",
        "harness": "mock",
        "config": {"tools": [], "user_input": True, **({"draft_lifecycle": {"policy": lifecycle.POLICY}} if explicit else {})},
    }
    initial = '!tool request_user_input {"prompt":"Which synthetic ticket?","schema":{"type":"string","minLength":2}}'
    row = db.DebugAttempt(
        attempt_id=str(uuid4()),
        debug_id="debug_" + uuid4().hex[:24],
        scope_id=workbench.user_scope(owner),
        tenant_id=owner.tenant_id,
        subject=owner.subject,
        source_agent=snapshot["agent_id"],
        source_version=snapshot["version"],
        snapshot=snapshot,
        snapshot_digest=common.digest({k: snapshot[k] for k in ("system_prompt", "model_alias", "harness", "config")}),
        input_text=initial,
        fingerprint="f" * 64,
        status="COMMITTED",
        revision=3,
        acknowledged=False,
        execution_started_at=datetime.now(UTC),
    )
    agent = draft_execution.agent_from_attempt(row)
    original = [{"role": "user", "content": initial}]
    async with db.SessionLocal() as session:
        session.add(db.WorkbenchScope(scope_id=row.scope_id, active_attempt=row.attempt_id, revision=1))
        run_id = await runner.persist_run(
            session, agent, owner.subject, None, rollout=draft_execution.ROLLOUT_PREFIX + row.attempt_id, initial_messages=original
        )
        session.add(db.RunInput(run_id=run_id, messages=original, fingerprint=invariant.message_hash(original)))
        row.result = {
            "protocol": draft_execution.PROTOCOL,
            "execution_mode": draft_execution.MODE,
            "formal_run": False,
            "external_effect": False,
            "run_id": run_id,
            "snapshot_digest": row.snapshot_digest,
            "text": "stale output must be replaced",
        }
        session.add(row)
        await session.commit()
    async for _ in runner.drive(run_id, agent, owner.subject, original, credential=owner.token, credential_subject=owner.subject):
        pass
    return row, run_id


async def _answer(run_id: str, owner: Principal) -> None:
    async with db.SessionLocal() as session:
        log = await EventLog(session).list(run_id)
    req = next(event for event in log if event.type == RunEventType.INPUT_REQUESTED)
    await lifecycle.authorize(run_id, owner)
    await user_input.provide_input(run_id, owner.subject, "answer", str(req.payload["call_id"]), "T-1001", user_token=owner.token)


async def _resume(run_id: str, owner: Principal, *, timeout_s: float = 180) -> list[Any]:
    plan = await lifecycle.prepare_resume(run_id, owner)
    assert plan is not None
    return [
        item
        async for item in messages.run_or_tail(
            run_id, lambda: lifecycle.drive_resume(plan, owner, timeout_s=timeout_s), since_seq=plan.since_seq, principal=owner
        )
    ]


def test_actual_private_pause_answer_resume_and_receipt(owner):
    async def run():
        row, run_id = await _seed(owner)
        assert lifecycle.validate_interactive(draft_execution.agent_from_attempt(row))
        suspended = await lifecycle.refresh(run_id, owner)
        assert suspended["run_state"] == "input-required" and suspended["execution_status"] == "awaiting_input"
        assert suspended["terminal"] is False and suspended["quality_capture_ready"] is False
        assert suspended["text"] == ""  # no invented completion text while waiting for input
        with pytest.raises(HTTPException, match="409"):
            await lifecycle.prepare_resume(run_id, owner)
        await _answer(run_id, owner)
        out = await _resume(run_id, owner)
        assert isinstance(out[-1], DoneEvent) and out[-1].stop_reason == "end_turn"
        final = await lifecycle.refresh(run_id, owner)
        assert final["run_state"] == "completed" and final["terminal"] and final["quality_capture_ready"]
        assert "T-1001" in final["text"] and final[lifecycle.RECEIPT]["dispatch"] == "OBSERVED"
        async with db.SessionLocal() as session:
            current = await session.get(db.DebugAttempt, row.attempt_id)
            assert current.revision == 3 and current.acknowledged is False
            assert await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == row.source_agent)) is None
            assert (await session.get(db.RunInput, run_id)).messages == [{"role": "user", "content": row.input_text}]

    asyncio.run(run())


def test_old_unprofiled_private_run_still_cannot_resume(owner):
    async def run():
        _, run_id = await _seed(owner, explicit=False)
        await _answer(run_id, owner)
        with pytest.raises(HTTPException) as error:
            await lifecycle.prepare_resume(run_id, owner)
        assert error.value.status_code == 409 and "explicit" in error.value.detail

    asyncio.run(run())


@pytest.mark.parametrize("change", ["subject", "tenant", "snapshot", "input", "rollout"])
def test_resume_rechecks_private_binding_and_input(owner, change):
    async def run():
        row, run_id = await _seed(owner)
        await _answer(run_id, owner)
        actor = owner
        async with db.SessionLocal() as session:
            if change in {"subject", "tenant"}:
                actor = replace(owner, **({"subject": "human:bob"} if change == "subject" else {"tenant_id": "other"}))
            elif change == "snapshot":
                current = await session.get(db.DebugAttempt, row.attempt_id)
                current.snapshot = current.snapshot | {"system_prompt": "tampered"}
            elif change == "input":
                current = await session.get(db.RunInput, run_id)
                current.messages = [{"role": "user", "content": "tampered"}]
            else:
                current = await session.get(db.RunEventRow, (run_id, 1))
                current.payload = current.payload | {"rollout": "formal"}
            await session.commit()
        with pytest.raises(HTTPException) as error:
            await lifecycle.prepare_resume(run_id, actor)
        assert error.value.status_code in {404, 409}

    asyncio.run(run())


def test_changed_client_messages_and_unleased_drive_rejected(owner):
    async def run():
        _, run_id = await _seed(owner)
        await _answer(run_id, owner)
        with pytest.raises(HTTPException):
            await lifecycle.prepare_resume(run_id, owner, [{"role": "user", "content": "new input"}])
        plan = await lifecycle.prepare_resume(run_id, owner)
        with pytest.raises(HTTPException) as error:
            await anext(lifecycle.drive_resume(plan, owner))
        assert "lease" in error.value.detail

    asyncio.run(run())


def test_committed_dispatch_claim_never_retries_same_unknown_wakeup(owner):
    async def run():
        _, run_id = await _seed(owner)
        await _answer(run_id, owner)
        plan = await lifecycle.prepare_resume(run_id, owner)
        async with lease.hold(run_id) as held:
            assert held is not None
            await lifecycle._claim(plan, owner)
        # Simulate a process stopping after persisted claim but before a reply.
        observed = await lifecycle.refresh(run_id, owner)
        assert observed["execution_status"] == "outcome_unknown"
        with pytest.raises(HTTPException) as error:
            await _resume(run_id, owner)
        assert "already dispatched" in error.value.detail
        async with db.SessionLocal() as session:
            log = await EventLog(session).list(run_id)
            assert not [event for event in log if event.type == RunEventType.MODEL_RESPONSE]

    asyncio.run(run())


def test_concurrent_resume_uses_one_driver_and_existing_lease_tail(owner, monkeypatch):
    async def run():
        _, run_id = await _seed(owner)
        await _answer(run_id, owner)
        monkeypatch.setenv("MOCK_TURN_DELAY_S", "0.15")
        first, second = await asyncio.gather(_resume(run_id, owner), _resume(run_id, owner))
        assert first[-1].stop_reason == second[-1].stop_reason == "end_turn"
        async with db.SessionLocal() as session:
            events = await EventLog(session).list(run_id)
            assert len([event for event in events if event.type == RunEventType.MODEL_RESPONSE]) == 1
            assert len([event for event in events if event.type == RunEventType.INPUT_PROVIDED]) == 1

    asyncio.run(run())


def test_revoked_current_agent_access_blocks_input_and_resume(owner, monkeypatch):
    from runtime.api.agent_access import AgentAccess

    async def run():
        row, run_id = await _seed(owner)
        await _answer(run_id, owner)
        monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
        async with db.SessionLocal() as session:
            session.add(AgentAccess(tenant_id=owner.tenant_id, agent_id=row.source_agent, allowlist=["human:bob"]))
            await session.commit()
        for operation in (lifecycle.authorize, lifecycle.prepare_resume, lifecycle.refresh):
            with pytest.raises(HTTPException) as error:
                await operation(run_id, owner)
            assert error.value.status_code == 404

    asyncio.run(run())


def test_actual_cancel_endpoint_closes_waiting_private_run(owner, client):
    row, run_id = asyncio.run(_seed(owner))
    acknowledged = client.post(
        f"/v1/draft-debug/attempts/{row.attempt_id}/acknowledge",
        json={"fingerprint": row.fingerprint, "revision": row.revision},
        headers={"Authorization": f"Bearer {owner.token}"},
    )
    assert acknowledged.status_code == 200, acknowledged.text
    response = client.post(f"/v1/runs/{run_id}/cancel", headers={"Authorization": f"Bearer {owner.token}"})
    assert response.status_code == 200, response.text
    result = asyncio.run(lifecycle.refresh(run_id, owner))
    assert result["run_state"] == "canceled" and result["terminal"] and not result["quality_capture_ready"]
    assert result["snapshot_digest"] == row.snapshot_digest
    repeated = client.post(f"/v1/runs/{run_id}/cancel", headers={"Authorization": f"Bearer {owner.token}"})
    assert repeated.status_code == 200 and repeated.json()["state"] == "canceled"  # existing idempotent cancel contract
    with pytest.raises(HTTPException):
        asyncio.run(lifecycle.prepare_resume(run_id, owner))


def test_formal_run_does_not_require_workbench_human_identity(owner):
    async def run():
        agent = db.AgentVersion(
            tenant_id=owner.tenant_id,
            agent_id="formal-" + uuid4().hex[:12],
            version="1",
            status="published",
            model_alias="mock",
            harness="mock",
            system_prompt="formal compatibility",
            config={"tools": []},
        )
        async with db.SessionLocal() as session:
            run_id = await runner.persist_run(session, agent, "service:test", None)
            await session.commit()
        service = Principal(subject="service:test", tenant_id=owner.tenant_id, auth_method="client_credentials")
        assert await lifecycle.authorize(run_id, service) is None
        assert await lifecycle.prepare_resume(run_id, service) is None
        assert await lifecycle.refresh(run_id, service) is None

    asyncio.run(run())


def test_real_blocking_resume_timeout_is_terminal_without_reexecution(owner, monkeypatch):
    async def run():
        _, run_id = await _seed(owner)
        await _answer(run_id, owner)
        monkeypatch.setenv("MOCK_TURN_DELAY_S", "2")
        output = await _resume(run_id, owner, timeout_s=0.05)
        assert output[-1].stop_reason == "error"
        result = await lifecycle.refresh(run_id, owner)
        assert result["run_state"] == "failed" and result["terminal"] and not result["quality_capture_ready"]
        async with db.SessionLocal() as session:
            log = await EventLog(session).list(run_id)
            assert any(event.payload.get("code") == "DRAFT_EXECUTION_TIMEOUT" for event in log)
        with pytest.raises(HTTPException):
            await lifecycle.prepare_resume(run_id, owner)

    asyncio.run(run())


def test_timeout_unknown_write_uses_existing_manual_reconciliation(owner):
    async def run():
        _, run_id = await _seed(owner)
        await _answer(run_id, owner)
        async with db.SessionLocal() as session:
            log = EventLog(session)
            await log.append(
                run_id, RunEventType.TOOL_REQUESTED, {"call_id": "write-1", "tool": "ticket.close_batch", "risk_level": "write"}
            )
            await log.append(
                run_id, RunEventType.TOOL_EXECUTING, {"call_id": "write-1", "tool": "ticket.close_batch", "operation_id": "op-1"}
            )
            await session.commit()
        output = await lifecycle._timeout(run_id)
        assert output[-1].stop_reason == "awaiting"
        result = await lifecycle.refresh(run_id, owner)
        assert result["run_state"] == "input-required" and result["execution_status"] == "outcome_unknown"
        assert not result["terminal"] and not result["quality_capture_ready"]

    asyncio.run(run())


@pytest.mark.parametrize("profile", [None, {}, {"policy": "unknown"}, {"policy": lifecycle.POLICY, "extra": True}])
def test_bad_explicit_lifecycle_policy_never_silently_downgrades(owner, profile):
    agent = db.AgentVersion(config={"draft_lifecycle": profile, "user_input": True})
    with pytest.raises(HTTPException):
        lifecycle.validate_interactive(agent)


def test_disabled_interactive_profile_rejected(owner, monkeypatch):
    agent = db.AgentVersion(config={"draft_lifecycle": {"policy": lifecycle.POLICY}, "user_input": True})
    monkeypatch.delenv("RUNTIME_DRAFT_INTERACTIVE")
    with pytest.raises(HTTPException) as error:
        lifecycle.validate_interactive(agent)
    assert error.value.status_code == 503
