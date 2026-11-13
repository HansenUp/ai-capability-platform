"""Owner-only continuation of explicitly governed, immutable local draft Runs.

The existing Run state machine, input rules, event replay and lease remain the
authority. A receipt records a single dispatch per suspension wakeup. A lost
reply or interrupted drive never makes that same wakeup dispatchable again.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import HTTPException
from sqlalchemy import CursorResult, select, update

from ai_contract import CardEvent, CardType, DoneEvent, ErrorEvent, Event, RunEvent, RunEventType, RunState
from runtime import credentials, draft_execution
from runtime.api import auth, workbench
from runtime.api.auth import Principal
from runtime.loop import runner, user_input
from runtime.loop.toolbroker import record_unknown_result
from runtime.run import invariant
from runtime.state import db
from runtime.state.eventlog import EventLog, current_fence

POLICY = "local-interactive-draft-v1"
WRITE_POLICY = "local-synthetic-write-v1"
RECEIPT = "draft_lifecycle"


def validate_interactive(agent: db.AgentVersion) -> bool:
    """Validate an explicit interactive profile; absence preserves old behavior."""
    cfg = agent.config or {}
    if "draft_lifecycle" not in cfg:
        return False
    if cfg["draft_lifecycle"] != {"policy": POLICY} or cfg.get("user_input") is not True:
        raise HTTPException(409, "interactive draft requires its fixed policy and user_input=true")
    if (
        os.environ.get("RUNTIME_DRAFT_INTERACTIVE") != "1"
        or auth.settings.runtime_env != "dev"
        or not auth.settings.auth_required
        or db.engine.url.get_backend_name() != "sqlite"
    ):
        raise HTTPException(503, "local interactive draft profile is disabled")
    if cfg.get("data_class", "public") != "public" or any(
        cfg.get(key) for key in ("skills", "hooks", "discovery", "summaries", "synthetic_rag")
    ):
        raise HTTPException(409, "interactive draft supports public synthetic input without auxiliary sources")
    return True


def enabled(agent: db.AgentVersion) -> bool:
    if validate_interactive(agent):
        return True
    return (
        (agent.config or {}).get("draft_tools") == {"policy": WRITE_POLICY}
        and os.environ.get("RUNTIME_DRAFT_WRITE") == "1"
        and auth.settings.runtime_env == "dev"
        and auth.settings.auth_required
        and db.engine.url.get_backend_name() == "sqlite"
    )


@dataclass(frozen=True)
class DraftRun:
    run: db.Run
    agent: db.AgentVersion


@dataclass(frozen=True)
class ResumePlan:
    run_id: str
    agent: db.AgentVersion
    messages: list[dict[str, Any]]
    wake_seq: int
    since_seq: int


async def authorize(run_id: str, principal: Principal) -> DraftRun | None:
    """Formal Runs return None; private Runs require exact current owner access."""
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, run_id)
        if run is None or run.tenant_id != principal.tenant_id:
            raise HTTPException(404, "Run unavailable")
    agent = await draft_execution.load_for_run(run, principal)
    if agent is not None:
        workbench.user_scope(principal)
    return DraftRun(run, agent) if agent is not None else None


def _wake(log: list[RunEvent]) -> int:
    return max(
        (
            event.seq
            for event in log
            if event.type == RunEventType.RUN_STATE_CHANGED
            and event.payload.get("from") in {RunState.INPUT_REQUIRED.value, RunState.AUTH_REQUIRED.value}
            and event.payload.get("to") == RunState.WORKING.value
        ),
        default=0,
    )


async def prepare_resume(
    run_id: str, principal: Principal, given: list[dict[str, Any]] | None = None
) -> ResumePlan | None:
    private = await authorize(run_id, principal)
    if private is None:
        return None
    if not enabled(private.agent):
        raise HTTPException(409, "isolated draft is one-shot without an explicit governed lifecycle profile")
    if private.run.state != RunState.WORKING:
        raise HTTPException(409, f"run state is {private.run.state}")
    async with db.SessionLocal() as session:
        log = await EventLog(session).list(run_id)
        stored = await session.get(db.RunInput, run_id)
    if stored is None or invariant.message_hash(stored.messages) != stored.fingerprint:
        raise HTTPException(409, "isolated draft initial input integrity differs")
    try:
        invariant.check_initial(log, stored.messages)
        if given is not None:
            invariant.check_initial(log, given)
    except invariant.InvariantViolation as exc:
        raise HTTPException(409, "messages differ from the isolated draft's immutable input") from exc
    wake_seq = _wake(log)
    if not wake_seq:
        raise HTTPException(409, "isolated draft has no authorized suspension wakeup; inspect or cancel instead")
    return ResumePlan(run_id, private.agent, list(stored.messages), wake_seq, wake_seq - 1)


async def _claim(plan: ResumePlan, principal: Principal) -> None:
    """Called only inside the existing run_or_tail lease's make_drive callback."""
    epoch = current_fence(plan.run_id)
    if epoch is None:
        raise HTTPException(409, "isolated draft continuation requires the Run execution lease")
    current = await prepare_resume(plan.run_id, principal, plan.messages)
    if current is None or current.wake_seq != plan.wake_seq:
        raise HTTPException(409, "isolated draft wakeup changed")
    async with db.SessionLocal() as session:
        row = await session.scalar(select(db.DebugAttempt).where(db.DebugAttempt.result["run_id"].as_string() == plan.run_id))
        if row is None:
            raise HTTPException(409, "isolated draft receipt unavailable")
        before = dict(row.result or {})
        previous = before.get(RECEIPT)
        if previous is not None:
            if (
                not isinstance(previous, dict)
                or type(previous.get("wake_seq")) is not int
                or previous["wake_seq"] >= plan.wake_seq
            ):
                raise HTTPException(409, "this draft wakeup was already dispatched; inspect or cancel, never replay an unknown result")
        policy = POLICY if "draft_lifecycle" in (current.agent.config or {}) else WRITE_POLICY
        receipt = {"policy": policy, "wake_seq": plan.wake_seq, "dispatch": "EXECUTING", "lease_epoch": epoch}
        runnable = select(db.Run.run_id).where(
            db.Run.run_id == plan.run_id, db.Run.state == RunState.WORKING.value, db.Run.lease_epoch == epoch
        )
        changed = await session.execute(
            update(db.DebugAttempt)
            .where(db.DebugAttempt.attempt_id == row.attempt_id, db.DebugAttempt.result == before, runnable.exists())
            .values(result=before | {RECEIPT: receipt})
            .execution_options(synchronize_session=False)
        )
        if cast(CursorResult[Any], changed).rowcount != 1:
            raise HTTPException(409, "isolated draft continuation was claimed concurrently")
        await session.commit()


def project(run: db.Run, events: list[RunEvent], result: dict[str, Any]) -> dict[str, Any]:
    """Pure current-Run projection; safe for a caller already holding a session."""
    state = RunState(run.state)
    response = next((event.payload for event in reversed(events) if event.type == RunEventType.MODEL_RESPONSE), None)
    status = {
        RunState.SUBMITTED: "running",
        RunState.WORKING: "running",
        RunState.AUTH_REQUIRED: "awaiting_approval",
        RunState.INPUT_REQUIRED: "awaiting_input",
        RunState.COMPLETED: "completed",
        RunState.FAILED: "failed",
        RunState.CANCELED: "canceled",
    }[state]
    lifecycle = result.get(RECEIPT)
    if state == RunState.WORKING:
        if isinstance(lifecycle, dict) and (
            lifecycle.get("dispatch") == "UNKNOWN"
            or (
                lifecycle.get("dispatch") == "EXECUTING"
                and (not run.lease_owner or run.lease_expires_at is None or run.lease_expires_at <= datetime.now(UTC))
            )
        ):
            status = "outcome_unknown"
        elif result.get("reason") in {"execution_outcome_unknown", "execution_lease_expired"}:
            status = "outcome_unknown"
    if state == RunState.INPUT_REQUIRED and user_input.pending_reconciles(events):
        status = "outcome_unknown"
    usage: dict[str, Any] | None = None
    if response is not None:
        usage = dict(response.get("usage") or {}) | runner.usage_tokens(events)
    return result | {
        "run_state": state.value,
        "execution_status": status,
        "terminal": state.terminal,
        "quality_capture_ready": (
            state == RunState.COMPLETED and response is not None and bool(response.get("text"))
            and result.get("quality_capture_supported") is not False
        ),
        "text": str(response.get("text", ""))[:16384] if response is not None else "",
        "usage": usage,
    }


async def refresh(run_id: str, principal: Principal, *, dispatch: str | None = None) -> dict[str, Any] | None:
    """Refresh only owner-authorized receipt fields without overwriting concurrent ACKs."""
    if await authorize(run_id, principal) is None:
        return None
    for _ in range(3):
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, run_id)
            row = await session.scalar(select(db.DebugAttempt).where(db.DebugAttempt.result["run_id"].as_string() == run_id))
            if run is None or row is None:
                raise HTTPException(409, "isolated draft receipt unavailable")
            before = dict(row.result or {})
            after = project(run, await EventLog(session).list(run_id), before)
            lifecycle = after.get(RECEIPT)
            if dispatch is not None and isinstance(lifecycle, dict):
                after[RECEIPT] = lifecycle | {"dispatch": dispatch}
                after = project(run, await EventLog(session).list(run_id), after)
            changed = await session.execute(
                update(db.DebugAttempt)
                .where(
                    db.DebugAttempt.attempt_id == row.attempt_id,
                    db.DebugAttempt.result == before,
                    select(db.Run.run_id).where(db.Run.run_id == run_id, db.Run.last_seq == run.last_seq).exists(),
                )
                .values(result=after)
                .execution_options(synchronize_session=False)
            )
            if cast(CursorResult[Any], changed).rowcount == 1:
                await session.commit()
                return after
    raise HTTPException(409, "isolated draft receipt changed concurrently; inspect current state")


async def _timeout(run_id: str) -> list[Event]:
    """Use the existing unknown-write reconciliation or terminal failure path."""
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, run_id)
        if run is None or RunState(run.state).terminal or run.state != RunState.WORKING:
            return []
        log = EventLog(session)
        unknown = user_input.pending_reconciles(await log.list(run_id))
        if unknown:
            card = dict(unknown[-1]) | ({"calls": unknown} if len(unknown) > 1 else {})
            await record_unknown_result(log, run_id, card, cause="DRAFT_EXECUTION_TIMEOUT")
            output: list[Event] = [
                CardEvent(card_type=CardType.RECONCILIATION_REQUIRED, payload=card),
                DoneEvent(run_id=run_id, stop_reason="awaiting"),
            ]
        else:
            message = "local draft continuation exceeded its execution deadline"
            await log.append(run_id, RunEventType.RUN_ERROR, {"code": "DRAFT_EXECUTION_TIMEOUT", "message": message})
            await log.transition(run_id, RunState.FAILED, "draft execution timeout")
            await credentials.delete_credential(run_id, session)
            output = [ErrorEvent(code="DRAFT_EXECUTION_TIMEOUT", message=message), DoneEvent(run_id=run_id, stop_reason="error")]
        await session.commit()
    return output


async def drive_resume(plan: ResumePlan, principal: Principal, *, timeout_s: float = 180) -> AsyncIterator[Event]:
    if not 0 < timeout_s <= 180:
        raise ValueError("draft execution deadline must be within 180 seconds")
    await _claim(plan, principal)
    observed = False
    try:
        events = cast(
            AsyncGenerator[Event, None],
            runner.drive(
                plan.run_id,
                plan.agent,
                principal.subject,
                plan.messages,
                credential=principal.token,
                credential_subject=principal.subject,
                credential_expires_at=credentials.token_expiry(principal.token) if principal.token else None,
            ),
        )
        try:
            async with asyncio.timeout(timeout_s), aclosing(events):
                async for event in events:
                    yield event
            observed = True
        except TimeoutError:
            for event in await _timeout(plan.run_id):
                yield event
            observed = True
    finally:
        # Even if this refresh fails (revocation, disconnect or database outage),
        # the committed EXECUTING claim continues to forbid a second dispatch.
        await refresh(plan.run_id, principal, dispatch="OBSERVED" if observed else "UNKNOWN")
