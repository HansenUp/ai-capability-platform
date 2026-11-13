"""Additional bounded source policies; never replaces the real Run regression."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from runtime.api.auth import Principal
from runtime.loop.toolbroker import hmac_json
from runtime.quality import attachment_evidence, tool_evidence
from runtime.run.invariant import message_hash
from runtime.state import db

SCOPE = "local-readonly-tool-and-synthetic-txt-quality-v1"
ATTACHMENT_RULES = {
    "schema": "quality-synthetic-attachments-v1",
    "scanner": "synthetic-only-v1",
    "max_files": 3,
    "max_file_bytes": 4096,
    "max_input_chars": 16000,
    "format": "UTF-8-TXT",
    "history": "none",
    "classification": "public-unchanged-redaction",
    "comparison": "exact-composed-input-and-source-registration",
    "unknown": "reject",
}


def types(agent: db.AgentVersion | None, cases: list[dict[str, Any]] | None) -> list[str]:
    result = []
    if agent is not None and tool_evidence.enabled(agent):
        result.append("tools")
    if any("attachment_evidence" in case for case in cases or []):
        result.append("attachments")
    return result


def rules(agent: db.AgentVersion | None, cases: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    active = types(agent, cases)
    if not active:
        return None
    if "tools" in active and agent is not None:
        tool_evidence.bounded(agent)
    return {
        "tools": tool_evidence.RULES if "tools" in active else None,
        "attachments": ATTACHMENT_RULES if "attachments" in active else None,
        "comparison": "exact-final-text-and-bound-source-evidence",
        "unknown": "reject",
    }


async def recheck_case(
    session: AsyncSession,
    agent: db.AgentVersion,
    principal: Principal | None,
    case: dict[str, Any],
    *,
    tenant_id: str,
    subject: str,
) -> None:
    """Current owner reads use JWT; release checks use conservative service rules."""
    from runtime.quality import governed_replay, local_generation

    await governed_replay.recheck_case(session, agent, principal, case, tenant_id, subject)
    await local_generation.recheck_case(session, agent, principal, case, tenant_id, subject)
    tools, attachments = case.get("tool_evidence"), case.get("attachment_evidence")
    if "tool_evidence" in case and "attachment_evidence" in case:
        raise HTTPException(409, "combined tool and attachment quality is unsupported")
    if "tool_evidence" in case:
        if not isinstance(tools, dict):
            raise HTTPException(409, "tool quality baseline unavailable")
        await tool_evidence.recheck(agent, principal, tools, tenant_id=tenant_id, subject=subject)
    elif tool_evidence.enabled(agent):
        raise HTTPException(409, "tool quality baseline requires tool evidence")
    if "attachment_evidence" in case:
        if not isinstance(attachments, dict) or not isinstance(case.get("input"), str):
            raise HTTPException(409, "attachment quality baseline unavailable")
        if principal is not None:
            await attachment_evidence.recheck(session, principal, attachments, case["input"])
        else:
            await attachment_evidence.recheck_service(session, attachments, case["input"], tenant_id, subject)
    if "tool_evidence" in case or "attachment_evidence" in case:
        from runtime.api.quality_capture import QualityCapture

        captured = await session.get(QualityCapture, case.get("capture_id"), populate_existing=True)
        if (
            captured is None or captured.tenant_id != tenant_id or captured.subject != subject
            or captured.agent_id != agent.agent_id or captured.input != case.get("input")
            or captured.expected_output != case.get("expected_output")
            or captured.preview_digest != case.get("capture_digest")
            or captured.source_digest != case.get("source_digest")
            or any(captured.source_binding.get(key) != case.get(key) for key in ("tool_evidence", "attachment_evidence"))
        ):
            raise HTTPException(409, "quality source capture binding changed")
        await original_source(
            session, captured.source_run_id, captured.source_digest, captured.input, tenant_id, subject
        )


async def original_source(
    session: AsyncSession, run_id: str, source_digest: str, input_text: str, tenant_id: str, subject: str
) -> None:
    """Reclassification or source mutation invalidates even a frozen baseline."""
    run = await session.get(db.Run, run_id, populate_existing=True)
    stored = await session.get(db.RunInput, run_id, populate_existing=True)
    events = list((await session.scalars(select(db.RunEventRow).where(
        db.RunEventRow.run_id == run_id
    ).order_by(db.RunEventRow.seq).limit(2001))).all())
    if (
        run is None or run.tenant_id != tenant_id or run.subject != subject or run.state != "completed"
        or stored is None or stored.messages != [{"role": "user", "content": input_text}]
        or stored.fingerprint != message_hash(stored.messages)
        or len(events) != run.last_seq or len(events) > 2000
        or any(event.seq != index for index, event in enumerate(events, 1))
        or any(event.payload.get("data_class", "public") != "public" or event.payload.get("taint") for event in events)
    ):
        raise HTTPException(409, "quality original source unavailable or reclassified")
    marker = events[0].payload.get("rollout") if events else None
    if isinstance(marker, str) and marker.startswith("isolated-draft:"):
        from runtime.draft_execution import agent_from_attempt
        from runtime.quality import common

        linked = await session.get(db.DebugAttempt, marker.removeprefix("isolated-draft:"), populate_existing=True)
        if (linked is None or linked.tenant_id != tenant_id or linked.subject != subject
                or (linked.result or {}).get("run_id") != run_id
                or (linked.result or {}).get("snapshot_digest") != linked.snapshot_digest):
            raise HTTPException(409, "quality private source Run binding changed")
        snapshot = agent_from_attempt(linked)
        source_binding = events[0].payload.get("quality_source") or {}
        if (source_binding.get("config_digest") != common.config_digest(snapshot)
                or source_binding.get("snapshot_digest") != common.snapshot_digest(snapshot)):
            raise HTTPException(409, "quality private source snapshot changed")
    actual = hmac_json({
        "protocol": "quality-capture-source-v1", "run_id": run_id, "input": stored.messages,
        "events": [{"seq": event.seq, "type": event.type, "payload": event.payload} for event in events],
    })
    if actual != source_digest:
        raise HTTPException(409, "quality original source evidence changed")
