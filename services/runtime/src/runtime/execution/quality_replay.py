"""Lease-owned continuation; source approvals never authorize a new child."""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select, update

from runtime import credentials
from runtime.api.auth import Principal
from runtime.loop import runner, user_input
from runtime.quality import datasets, regression
from runtime.state import db
from runtime.state.eventlog import EventLog
from runtime.worker import lease


def enabled(agent: db.AgentVersion) -> bool:
    return (agent.config or {}).get("quality_governed") == {"policy": "local-governed-replay-v1"}


async def drive(run_id, agent, inputs, principal: Principal, case) -> None:
    async for _ in runner.drive(run_id, agent, principal.subject, inputs, credential=principal.token,
                                credential_expires_at=credentials.token_expiry(principal.token or "")):
        pass
    if "interactive_evidence" in case:
        from runtime.quality.interactive_evidence import replay_answer

        async with db.SessionLocal() as session:
            run = await session.get(db.Run, run_id)
            events = await EventLog(session).list(run_id)
        if run is not None and run.state == "input-required":
            call_id, answer = replay_answer(case, events)
            await user_input.provide_input(run_id, principal.subject, "answer", call_id, answer, user_token=principal.token)
            async for _ in runner.drive(run_id, agent, principal.subject, inputs, credential=principal.token,
                                        credential_expires_at=credentials.token_expiry(principal.token or "")):
                pass


async def start(run_id, agent, inputs, principal: Principal, case) -> None:
    async with lease.hold(run_id) as held:
        if held is None:
            raise HTTPException(409, "quality child lease unavailable; observe only")
        await drive(run_id, agent, inputs, principal, case)


async def continue_child(regression_id: str, run_id: str, seq: int, principal: Principal) -> None:
    from runtime.execution.quality_access import resolve

    async with lease.hold(run_id) as held:
        if held is None:
            raise HTTPException(409, "quality child is already executing; observe its receipt")
        async with db.SessionLocal() as session:
            parent = await regression.owned(session, regression_id, principal)
            child = await session.scalar(select(regression.QualityRegressionChild).where(
                regression.QualityRegressionChild.regression_id == regression_id,
                regression.QualityRegressionChild.run_id == run_id))
            run = await session.get(db.Run, run_id, populate_existing=True)
            if parent.status != "EXECUTING" or child is None or run is None or run.subject != principal.subject:
                raise HTTPException(409, "quality continuation unavailable")
            agent = await resolve(run, principal)
            if agent is None or not enabled(agent) or run.state != "working" or run.last_seq != seq:
                raise HTTPException(409, "quality child needs a current fresh approval and exact receipt")
            dataset = await datasets.owned(session, parent.dataset_id, principal)
            case = next(c for c in dataset.frozen_cases or [] if c["case_id"] == child.case_id)
            stored = await session.get(db.RunInput, run_id)
            if stored is None:
                raise HTTPException(409, "quality input unavailable")
            changed = await session.execute(update(regression.QualityRegressionChild).where(
                regression.QualityRegressionChild.id == child.id,
                regression.QualityRegressionChild.state == "auth-required",
            ).values(state="RESUMING"))
            if changed.rowcount != 1:
                raise HTTPException(409, "quality wakeup already dispatched; never retry an unknown outcome")
            inputs = stored.messages
            await session.commit()
        try:
            await drive(run_id, agent, inputs, principal, case)
        except BaseException:
            # The committed RESUMING receipt survives disconnection and forbids replay.
            raise
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, run_id, populate_existing=True)
            await session.execute(update(regression.QualityRegressionChild).where(
                regression.QualityRegressionChild.run_id == run_id).values(state=run.state if run else "UNKNOWN"))
            if run is None or run.state not in {"completed", "auth-required"}:
                parent = await session.get(regression.QualityRegression, regression_id)
                if parent.status == "EXECUTING":
                    parent.status = "UNKNOWN" if run is None else "STOPPED_PARTIAL"
            await session.commit()
