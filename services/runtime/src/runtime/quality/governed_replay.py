"""Bounded governed replay policies and source revalidation; approvals are never copied."""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from runtime.api.auth import Principal
from runtime.execution import governed_profile
from runtime.quality import common, interactive_evidence, write_evidence
from runtime.state import db

SCOPE = governed_profile.SCOPE
FIELDS = ("interactive_evidence", "write_evidence")


def enabled(agent: db.AgentVersion) -> bool:
    return governed_profile.enabled(agent)


def bounded(agent: db.AgentVersion) -> bool:
    kind = governed_profile.kind_of(agent)
    if kind is None:
        return False
    if not (interactive_evidence.bounded(agent) if kind == "interactive" else write_evidence.bounded(agent)):
        raise HTTPException(409, "governed quality configuration unavailable")
    return True


def types(agent: db.AgentVersion | None) -> list[str]:
    kind = governed_profile.kind_of(agent) if agent is not None else None
    return [kind] if kind is not None else []


def rules(agent: db.AgentVersion | None) -> dict[str, Any] | None:
    kinds = types(agent)
    if not kinds:
        return None
    assert agent is not None
    bounded(agent)
    return {"interactive": interactive_evidence.RULES if kinds == ["interactive"] else None,
            "write": write_evidence.RULES if kinds == ["write"] else None,
            "comparison": "exact-final-text-and-bound-new-execution", "approval_reuse": "never-copy-source-approval", "unknown": "reject"}


async def validate_run(session: AsyncSession, agent: db.AgentVersion, principal: Principal | None,
                       text: str, events: list[Any], tenant_id: str, subject: str) -> dict[str, Any]:
    if not bounded(agent):
        return {}
    if types(agent) == ["interactive"]:
        return {"interactive_evidence": interactive_evidence.validate_run(agent, text, events)}
    return {"write_evidence": await write_evidence.validate_run(session, agent, principal, events,
                                                               tenant_id=tenant_id, subject=subject)}


async def recheck_case(session: AsyncSession, agent: db.AgentVersion, principal: Principal | None,
                       case: dict[str, Any], tenant_id: str, subject: str) -> None:
    if not enabled(agent) and not any(field in case for field in FIELDS):
        return
    bounded(agent)
    present = [field for field in FIELDS if field in case]
    expected = ["interactive_evidence"] if types(agent) == ["interactive"] else ["write_evidence"]
    if (present != expected or any(key in case for key in (
            "rag_evidence", "tool_evidence", "attachment_evidence", "local_generation_evidence"))):
        raise HTTPException(409, "governed baseline source incompatible")
    if present == ["interactive_evidence"]:
        await interactive_evidence.recheck_case(session, agent, principal, case, tenant_id, subject)
        return
    from runtime.api.quality_capture import QualityCapture
    from runtime.quality.source_contracts import original_source

    metadata = case["write_evidence"]
    write_evidence.stable_evidence(metadata)
    captured = await session.get(QualityCapture, case.get("capture_id"), populate_existing=True)
    if (captured is None or captured.tenant_id != tenant_id or captured.subject != subject or captured.agent_id != agent.agent_id
            or captured.input != case.get("input") or captured.expected_output != case.get("expected_output")
            or captured.preview_digest != case.get("capture_digest") or captured.source_digest != case.get("source_digest")
            or captured.source_binding.get("write_evidence") != metadata):
        raise HTTPException(409, "write capture binding differs")
    await original_source(session, captured.source_run_id, captured.source_digest, captured.input, tenant_id, subject)
    source = await session.get(db.Run, captured.source_run_id, populate_existing=True)
    if source is None:
        raise HTTPException(409, "write source unavailable")
    if principal is not None:
        original_agent = await common.authorize_run_agent(session, principal, source)
    else:
        from runtime.quality.report import _owner_access

        if not await _owner_access(session, source, None):
            raise HTTPException(409, "write source owner grant unavailable")
        original_agent = agent
        linked = await session.scalar(select(db.DebugAttempt).where(db.DebugAttempt.result["run_id"].as_string() == source.run_id))
        if linked is not None:
            from runtime.draft_execution import agent_from_attempt

            original_agent = agent_from_attempt(linked)
            first = await session.get(db.RunEventRow, (source.run_id, 1))
            if (linked.tenant_id != tenant_id or linked.subject != subject or first is None
                    or first.payload.get("rollout") != "isolated-draft:" + linked.attempt_id
                    or (linked.result or {}).get("snapshot_digest") != linked.snapshot_digest):
                raise HTTPException(409, "write private source binding differs")
    rows = list((await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == source.run_id)
                                      .order_by(db.RunEventRow.seq).limit(2001))).all())
    actual = await write_evidence.validate_run(session, original_agent, principal, rows, tenant_id=tenant_id, subject=subject)
    if actual != metadata:
        raise HTTPException(409, "write source evidence changed")
