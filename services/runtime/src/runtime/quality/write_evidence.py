"""Bounded synthetic-write provenance; each replay needs its own live approval.

This module never executes, approves or retries a write. The existing broker,
Run-scoped operation and approval API remain the authority for every child Run.
"""
from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from runtime.api.auth import Principal
from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.execution import draft_tools
from runtime.guard import gate
from runtime.loop.toolbroker import hmac_json
from runtime.quality import common
from runtime.state import db

POLICY = "fresh-approved-synthetic-write-quality-v1"
SCHEMA = "quality-local-synthetic-write-v1"
RULES = {
    "policy": POLICY,
    "tool": draft_tools.TOOL,
    "execution": "existing-local-synthetic-broker",
    "business_effect": False,
    "max_calls": 1,
    "comparison": "exact-final-text-and-spec-input-output-hashes",
    "approval": "new-run-new-operation-different-human-current-permission-valid-at-execution",
    "approval_reuse": "never-copy-source-approval",
    "idempotency": "existing-run-scoped-operation",
    "service_owner_acl": "explicit-identity-or-unrestricted-no-inferred-claims",
    "unknown": "reject",
}


def enabled(agent: db.AgentVersion) -> bool:
    return draft_tools.enabled(agent) and "quality_governed" in (agent.config or {})


def bounded(agent: db.AgentVersion) -> bool:
    if not enabled(agent):
        return False
    if ((agent.config or {}).get("quality_governed") != {"policy": "local-governed-replay-v1"}
            or os.environ.get("RUNTIME_GOVERNED_QUALITY") != "1"
            or any(key in (agent.config or {}) for key in ("draft_lifecycle", "synthetic_rag", "local_generation", "quality_tools"))):
        raise HTTPException(409, "explicit governed quality profile required")
    return draft_tools.bounded(agent)


def binding(agent: db.AgentVersion) -> dict[str, Any]:
    if not bounded(agent):
        raise HTTPException(409, "synthetic write quality opt-in unavailable")
    value = draft_tools.validate_specs(agent)
    if value is None:
        raise HTTPException(409, "synthetic write quality profile unavailable")
    return value


def _hash(value: Any) -> str:
    try:
        data = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
        if len(data.encode()) > 16384:
            raise ValueError("large evidence")
        return common.digest(value)
    except (ValueError, TypeError, RecursionError) as exc:
        raise HTTPException(409, "synthetic write quality JSON unavailable") from exc


def _human(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"human:[^\s\x00-\x1f]{1,120}", value) is not None


def _time(value: Any) -> datetime:
    try:
        result = datetime.fromisoformat(value) if isinstance(value, str) else value
        if not isinstance(result, datetime) or result.tzinfo is None:
            raise ValueError("timezone required")
        return result.astimezone(UTC)
    except (TypeError, ValueError) as exc:
        raise HTTPException(409, "synthetic write approval time unavailable") from exc


async def recheck(
    agent: db.AgentVersion, principal: Principal | None, evidence: dict[str, Any], *,
    tenant_id: str | None = None, subject: str | None = None,
) -> None:
    """Current permission only: require_approval means no authority to execute yet."""
    current = await draft_tools.validate_current(agent, principal) if principal is not None else None
    owner = current.subject if current else subject
    if tenant_id is not None and tenant_id != agent.tenant_id:
        raise HTTPException(404, "synthetic write quality owner unavailable")
    if current is None:
        if tenant_id != agent.tenant_id or not _human(owner):
            raise HTTPException(404, "synthetic write quality authoritative owner unavailable")
        await draft_tools.validate_owner_access(agent, str(owner))
    else:
        async with db.SessionLocal() as session:
            await common.authorize_snapshot(session, current, agent)
    stable_evidence(evidence)
    if evidence["binding"] != binding(agent):
        raise HTTPException(409, "synthetic write quality descriptor changed")
    # Metadata carries only hashes. Recover the authoritative request instead
    # of checking policy with empty parameters or trusting caller-supplied JSON.
    async with db.SessionLocal() as session:
        source = await session.get(db.Run, evidence["source_run_id"], populate_existing=True)
        requested = list((await session.scalars(select(db.RunEventRow).where(
            db.RunEventRow.run_id == evidence["source_run_id"], db.RunEventRow.type == "tool.requested"
        ).order_by(db.RunEventRow.seq).limit(2))).all())
    if (source is None or source.tenant_id != agent.tenant_id or source.subject != owner
            or source.agent_id != agent.agent_id or source.agent_version != agent.version
            or source.state != "completed" or len(requested) != 1
            or requested[0].payload.get("tool") != draft_tools.TOOL):
        raise HTTPException(409, "synthetic write quality current request unavailable")
    arguments = requested[0].payload.get("input")
    draft_tools.validate_input(arguments)
    if not isinstance(arguments, dict) or _hash(arguments) != evidence["input_digest"]:
        raise HTTPException(409, "synthetic write quality current parameters changed")
    cfg = agent.config or {}
    redlines = cfg.get("redlines") or {}
    if not isinstance(redlines, dict) or not isinstance(redlines.get("deny_tools", []), list):
        raise HTTPException(409, "synthetic write quality redlines unavailable")
    ctx = gate.GateContext(
        subject=str(owner), agent_id=agent.agent_id, agent_version=agent.version, tenant_id=agent.tenant_id,
        principal_sub=str(owner).removeprefix("human:"), principal_tenant=agent.tenant_id,
        roles=tuple(sorted(current.roles)) if current else (), deny_tools=set(redlines.get("deny_tools", [])),
    )
    decision = await gate.evaluate(ctx, LOCAL_TOOLS[draft_tools.TOOL], arguments, "quality-fresh-approval-required")
    if decision.decision != "require_approval":
        raise HTTPException(409, "synthetic write quality current policy unavailable")
    if current is not None:
        await draft_tools.validate_current(agent, current)
    else:
        await draft_tools.validate_owner_access(agent, str(owner))


async def validate_run(
    session: AsyncSession, agent: db.AgentVersion, principal: Principal | None, events: list[Any], *,
    tenant_id: str | None = None, subject: str | None = None,
) -> dict[str, Any] | None:
    """Validate one completed real broker write; no reconciled or uncertain success."""
    if not bounded(agent):
        return None
    if not events or len(events) > 2000 or any(
        type(event.seq) is not int or event.seq != index or not isinstance(event.payload, dict)
        for index, event in enumerate(events, 1)
    ):
        raise HTTPException(409, "synthetic write quality event sequence unavailable")
    run_id = events[0].run_id
    run = await session.get(db.Run, run_id, populate_existing=True)
    owner = principal.subject if principal is not None else subject
    if (
        run is None or run.state != "completed" or run.last_seq != len(events)
        or run.tenant_id != agent.tenant_id or run.subject != owner
        or run.agent_id != agent.agent_id or run.agent_version != agent.version
        or any(event.run_id != run_id for event in events)
        or any(event.payload.get("data_class", "public") != "public" or event.payload.get("taint")
               or event.payload.get("thinking") or event.payload.get("reasoning")
               or event.type in {"run.error", "context.compacted"} or event.type.startswith(("input.", "rag.")) for event in events)
    ):
        raise HTTPException(409, "synthetic write quality source unavailable or uncertain")
    created = events[0]
    source_binding = created.payload.get("quality_source")
    expected_binding = common.source_binding(agent)
    if (created.type != "run.created" or created.payload.get("agent_id") != agent.agent_id
            or created.payload.get("agent_version") != agent.version or created.payload.get("subject") != owner
            or not isinstance(source_binding, dict)
            or type(source_binding.get("agent_revision")) is not int or source_binding["agent_revision"] < 1
            or any(source_binding.get(key) != expected_binding[key] for key in ("protocol", "config_digest", "snapshot_digest"))):
        raise HTTPException(409, "synthetic write quality snapshot identity differs")
    actual = [event for event in events if event.type == "context.assembled"]
    catalog = binding(agent)
    if not actual or any(event.payload.get("draft_tools") != catalog for event in actual):
        raise HTTPException(409, "synthetic write quality executed catalog differs")
    records = [event for event in events if event.type.startswith("tool.")]
    expected = ["tool.requested", "tool.decision", "tool.approved", "tool.decision", "tool.executing", "tool.executed", "tool.result"]
    if [event.type for event in records] != expected:
        raise HTTPException(409, "synthetic write quality fresh approval trace unavailable")
    request, pending, approved, allowed, executing, executed, result = [event.payload for event in records]
    call_id, arguments = request.get("call_id"), request.get("input")
    draft_tools.validate_input(arguments)
    phash = gate.params_hash(arguments)
    approver = approved.get("approver")
    if (
        not isinstance(call_id, str) or not call_id or request.get("tool") != draft_tools.TOOL
        or request.get("risk_level") != "write_high" or any(key in request for key in ("effective_input", "hooks", "batch"))
        or any(payload.get("call_id") != call_id or payload.get("hooks") for payload in
               (pending, approved, allowed, executing, executed, result))
        or pending.get("decision") != "require_approval" or allowed.get("decision") != "allow"
        or any(payload.get("params_hash") != phash for payload in (pending, approved, allowed, executing))
        or any(not isinstance(payload.get("policy_decision_id"), str) or not payload["policy_decision_id"]
               or payload.get("sandbox_level") != "read-only" for payload in (pending, allowed))
        or not _human(approver) or approver == owner
        or executing.get("tool") != draft_tools.TOOL or executed.get("tool") != draft_tools.TOOL
        or executing.get("credential_subject") or executed.get("reconciled")
        or result.get("status") != "ok" or result.get("data_class") != "public"
        or result.get("output_ref") is not None or result.get("artifact_data_class") or result.get("skill")
        or min(event.seq for event in actual) >= records[0].seq
    ):
        raise HTTPException(409, "synthetic write quality approval or result binding differs")
    if not (_time(created.ts) <= _time(records[2].ts) < _time(approved.get("expires_at")) and
            _time(records[4].ts) < _time(approved.get("expires_at")) and
            _time(records[2].ts) <= _time(records[4].ts)):
        raise HTTPException(409, "synthetic write quality approval expired at execution")
    operation_id = executing.get("operation_id")
    ctx = gate.GateContext(subject=str(owner), agent_id=agent.agent_id, agent_version=agent.version,
                           tenant_id=agent.tenant_id, run_id=run_id)
    if operation_id != gate.idempotency_key(ctx, call_id, arguments) or records[5].idempotency_key != operation_id:
        raise HTTPException(409, "synthetic write quality operation identity differs")
    operation = await session.get(db.ToolOperation, operation_id, populate_existing=True)
    output = result.get("output")
    if output not in ({"closed": arguments["ids"]}, {"simulation": True, "external_effect": False}):
        raise HTTPException(409, "synthetic write quality result is outside local synthetic profile")
    if (operation is None or operation.run_id != run_id or operation.call_id != call_id
            or operation.status != "executed" or operation.result_hash != hmac_json(output)):
        raise HTTPException(409, "synthetic write quality operation outcome unavailable")
    await draft_tools.validate_owner_access(agent, str(approver))
    value = {
        "schema": SCHEMA, "policy": POLICY, "policy_digest": common.digest(RULES), "binding": catalog,
        "call_count": 1, "approval_required": True, "fresh_approval_verified": True,
        "source_run_id": run_id, "operation_id": operation_id, "approval_digest": _hash(approved),
        "input_digest": _hash(arguments), "output_digest": _hash(output),
    }
    await recheck(agent, principal, value, tenant_id=tenant_id, subject=subject)
    return value


def stable_evidence(value: Any) -> dict[str, Any] | None:
    """Only volatile identities differ; each side must first pass validate_run."""
    if value is None:
        return None
    keys = {"schema", "policy", "policy_digest", "binding", "call_count", "approval_required", "fresh_approval_verified",
            "source_run_id", "operation_id", "approval_digest", "input_digest", "output_digest"}
    if (not isinstance(value, dict) or set(value) != keys or value.get("schema") != SCHEMA or value.get("policy") != POLICY
            or value.get("policy_digest") != common.digest(RULES) or type(value.get("call_count")) is not int
            or value["call_count"] != 1 or value.get("approval_required") is not True
            or value.get("fresh_approval_verified") is not True
            or not isinstance(value.get("source_run_id"), str) or re.fullmatch(r"run_[a-f0-9]{20}", value["source_run_id"]) is None
            or not isinstance(value.get("operation_id"), str) or not value["operation_id"].startswith(value["source_run_id"] + ":")
            or any(not isinstance(value.get(key), str) or re.fullmatch(r"[a-f0-9]{64}", value[key]) is None
                   for key in ("approval_digest", "input_digest", "output_digest"))):
        raise HTTPException(409, "synthetic write quality metadata unavailable")
    _hash(value)
    return {key: item for key, item in value.items() if key not in {"source_run_id", "operation_id", "approval_digest"}}


def distinct_replay(source: dict[str, Any], child: dict[str, Any]) -> None:
    if (stable_evidence(source) != stable_evidence(child) or source["source_run_id"] == child["source_run_id"]
            or source["operation_id"] == child["operation_id"]):
        raise HTTPException(409, "synthetic write regression requires a newly approved distinct Run and operation")
