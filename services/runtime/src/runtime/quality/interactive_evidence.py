"""Explicitly consented public synthetic answers, replayed through real input rules.

This module never writes completion events or grants approval. Frozen answers are
data, bound to the exact pending request of each newly executed child Run.
"""
from __future__ import annotations

import json
import math
import os
import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from runtime.api import auth
from runtime.api.auth import Principal
from runtime.execution import draft_lifecycle
from runtime.loop import user_input
from runtime.model_versions import _model_path
from runtime.quality import common
from runtime.run.invariant import message_hash
from runtime.state import db

POLICY = "local-governed-replay-v1"
SCHEMA = "quality-public-interactive-evidence-v1"
MAX_ANSWER_BYTES = 4096
RULES = {
    "schema": SCHEMA,
    "policy": POLICY,
    "tool": "request_user_input",
    "max_interactions": 1,
    "max_answer_bytes": MAX_ANSWER_BYTES,
    "max_answer_depth": 8,
    "classification": "public-unchanged-redaction",
    "replay": "fresh-run-real-pending-input-and-schema-validated-answer",
    "comparison": "exact-final-text-and-prompt-schema-answer",
    "authorization": "current-owner-or-explicit-service-owner-grant",
    "unknown": "reject",
}


def enabled(agent: db.AgentVersion) -> bool:
    cfg = agent.config or {}
    return "draft_lifecycle" in cfg and "quality_governed" in cfg


def bounded(agent: db.AgentVersion) -> bool:
    if not enabled(agent):
        return False
    cfg = agent.config or {}
    if (
        cfg.get("quality_governed") != {"policy": POLICY}
        or cfg.get("draft_lifecycle") != {"policy": draft_lifecycle.POLICY}
        or cfg.get("user_input") is not True
        or cfg.get("tools") != []
        or cfg.get("data_class", "public") != "public"
        or agent.harness != "mock"
        or _model_path(agent, auth.settings) != "model_free"
        or agent.retrieval_config
        or any(key in cfg for key in ("synthetic_rag", "local_generation", "draft_tools", "quality_tools"))
        or any(cfg.get(key) for key in (
            "skills", "hooks", "discovery", "summaries", "parallel_tool_calls", "resource_mounts", "knowledge", "retrieval", "rag",
        ))
    ):
        raise HTTPException(409, "interactive quality configuration unsupported")
    if os.environ.get("RUNTIME_GOVERNED_QUALITY") != "1":
        raise HTTPException(409, "explicit governed quality profile unavailable")
    draft_lifecycle.validate_interactive(agent)
    return True


def _clean_json(value: Any, depth: int = 0) -> None:
    from runtime.api.quality_capture import clean

    if depth > 8:
        raise HTTPException(409, "interactive answer JSON exceeds depth policy")
    if isinstance(value, str):
        if clean(value) != value:
            raise HTTPException(409, "interactive text requires redaction")
    elif value is None or type(value) in {bool, int}:
        return
    elif type(value) is float:
        if not math.isfinite(value):
            raise HTTPException(409, "interactive answer JSON must be finite")
    elif isinstance(value, list):
        for item in value:
            _clean_json(item, depth + 1)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise HTTPException(409, "interactive answer JSON keys invalid")
            _clean_json(key, depth + 1)
            _clean_json(item, depth + 1)
    else:
        raise HTTPException(409, "interactive answer requires bounded public JSON")


def _public(value: Any) -> None:
    try:
        _clean_json(value)
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8", errors="strict")
        if len(raw) > MAX_ANSWER_BYTES:
            raise ValueError("too large")
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise HTTPException(409, "interactive answer outside public JSON policy") from exc


def _request(events: list[Any], *, pending: bool) -> tuple[Any, Any]:
    requests = [e for e in events if e.type == "tool.requested"]
    inputs = [e for e in events if e.type == "input.requested"]
    if len(requests) != 1 or len(inputs) != 1:
        raise HTTPException(409, "exactly one synthetic interaction required")
    requested, asked = requests[0], inputs[0]
    payload = requested.payload
    if (
        requested.seq >= asked.seq
        or payload.get("tool") != user_input.TOOL_NAME
        or payload.get("risk_level") != "read"
        or any(payload.get(key) for key in ("hooks", "reasoning", "batch", "effective_input"))
        or not isinstance(payload.get("call_id"), str)
        or asked.payload.get("kind") != "answer"
        or asked.payload.get("call_id") != payload["call_id"]
    ):
        raise HTTPException(409, "interactive request binding differs")
    try:
        prompt, schema = user_input.parse_request(payload.get("input"))
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(409, "interactive request schema unavailable") from exc
    if asked.payload.get("prompt") != prompt or asked.payload.get("schema") != schema:
        raise HTTPException(409, "interactive prompt or schema differs")
    _public(prompt)
    if schema is not None:
        _public(schema)
    if pending and any(e.type in {"input.provided", "tool.result"} for e in events):
        raise HTTPException(409, "new child interaction has already been answered")
    return requested, asked


def validate_run(agent: db.AgentVersion, text: str, events: list[Any]) -> dict[str, Any] | None:
    if not bounded(agent):
        return None
    _public(text)
    if (
        not events or len(events) > 2000
        or any(e.seq != i for i, e in enumerate(events, 1))
        or events[0].type != "run.created"
        or sum(e.type == "run.created" for e in events) != 1
        or any(e.payload.get("data_class", "public") != "public" or e.payload.get("taint")
               or e.payload.get("thinking") or e.payload.get("reasoning") for e in events)
        or any(e.type.startswith(("rag.", "approval.")) or e.type in {
            "run.error", "context.compacted", "tool.decision", "tool.executing", "tool.executed", "tool.approved", "tool.rejected",
        } for e in events)
    ):
        raise HTTPException(409, "interactive event evidence unavailable or nonpublic")
    created = events[0].payload
    binding = created.get("quality_source")
    if (not isinstance(binding, dict)
            or any(binding.get(key) != value for key, value in common.source_binding(agent).items() if key != "agent_revision")
            or type(binding.get("agent_revision")) is not int or binding["agent_revision"] < 1
            or created.get("initial_messages_hash") != message_hash([{"role": "user", "content": text}])
            or created.get("attachments") or created.get("inherited_taint")):
        raise HTTPException(409, "interactive initial snapshot differs")
    requested, asked = _request(events, pending=False)
    provided = [e for e in events if e.type == "input.provided"]
    results = [e for e in events if e.type == "tool.result"]
    if len(provided) != 1 or len(results) != 1:
        raise HTTPException(409, "interactive answer evidence incomplete")
    supplied, result = provided[0], results[0]
    call_id = requested.payload["call_id"]
    if (not requested.seq < asked.seq < supplied.seq < result.seq
            or supplied.payload.get("kind") != "answer" or supplied.payload.get("call_id") != call_id
            or result.payload.get("call_id") != call_id or result.payload.get("status") != "ok"
            or result.payload.get("data_class") != "public" or result.payload.get("output_ref")
            or result.payload.get("hooks") or result.payload.get("raw_output_hmac")):
        raise HTTPException(409, "interactive answer result binding differs")
    answer = result.payload.get("output")
    _public(answer)
    try:
        user_input.validate_answer(asked.payload.get("schema"), answer)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(409, "interactive answer violates original schema") from exc
    responses = [e for e in events if e.type == "model.response"]
    if not responses or len(responses) > 3 or responses[-1].seq <= result.seq:
        raise HTTPException(409, "interactive final model response unavailable")
    _public(responses[-1].payload.get("text"))
    completed = [e for e in events if e.type == "run.state_changed" and e.payload.get("to") == "completed"]
    if len(completed) != 1 or completed[0].seq <= responses[-1].seq:
        raise HTTPException(409, "interactive source did not complete after answer")
    metadata = {"schema": SCHEMA, "policy": POLICY, "input_sha256": common.digest(text),
                "prompt": asked.payload["prompt"], "answer_schema": asked.payload.get("schema"), "answer": answer,
                "answer_sha256": common.digest(answer), "call_id": call_id, "request_seq": asked.seq,
                "provided_seq": supplied.seq, "result_seq": result.seq}
    return metadata | {"evidence_digest": common.digest(metadata)}


def _frozen(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != {
        "schema", "policy", "input_sha256", "prompt", "answer_schema", "answer", "answer_sha256", "call_id",
        "request_seq", "provided_seq", "result_seq", "evidence_digest",
    }:
        raise HTTPException(409, "frozen interactive evidence unavailable")
    if (value.get("schema") != SCHEMA or value.get("policy") != POLICY
            or any(not isinstance(value.get(key), str) or re.fullmatch(r"[a-f0-9]{64}", value[key]) is None
                   for key in ("input_sha256", "answer_sha256", "evidence_digest"))
            or not isinstance(value.get("call_id"), str) or not 1 <= len(value["call_id"]) <= 128
            or any(type(value.get(key)) is not int or value[key] < 1 for key in ("request_seq", "provided_seq", "result_seq"))
            or not value["request_seq"] < value["provided_seq"] < value["result_seq"]
            or value.get("answer_sha256") != common.digest(value.get("answer"))
            or value.get("evidence_digest") != common.digest({k: v for k, v in value.items() if k != "evidence_digest"})):
        raise HTTPException(409, "frozen interactive evidence digest differs")
    for key in ("prompt", "answer_schema", "answer"):
        _public(value[key])
    return value


def stable(value: Any) -> Any:
    if value is None:
        return None
    frozen = _frozen(value)
    return {key: item for key, item in frozen.items() if key not in {
        "call_id", "request_seq", "provided_seq", "result_seq", "evidence_digest",
    }}


def replay_answer(case: dict[str, Any], events: list[Any]) -> tuple[str, Any]:
    """Return data for real provide_input; never write events or mark completion."""
    frozen = _frozen(case.get("interactive_evidence"))
    if frozen["input_sha256"] != common.digest(case.get("input")):
        raise HTTPException(409, "frozen interactive input differs")
    if (not events or events[0].type != "run.created" or len(events) > 2000
            or events[0].payload.get("initial_messages_hash") != message_hash([{"role": "user", "content": case.get("input")}])
            or any(e.seq != i for i, e in enumerate(events, 1))
            or any(e.payload.get("data_class", "public") != "public" or e.payload.get("taint") for e in events)
            or any(e.type.startswith(("rag.", "approval.")) or e.type == "run.error" for e in events)):
        raise HTTPException(409, "new child pending input provenance differs")
    requested, asked = _request(events, pending=True)
    if asked.payload.get("prompt") != frozen["prompt"] or asked.payload.get("schema") != frozen["answer_schema"]:
        raise HTTPException(409, "new child pending request differs from frozen consent")
    try:
        user_input.validate_answer_request(events, requested.payload["call_id"], frozen["answer"])
    except (ValueError, user_input.InputNotPending) as exc:
        raise HTTPException(409, "new child does not accept the frozen answer") from exc
    return requested.payload["call_id"], frozen["answer"]


async def recheck_case(session: AsyncSession, agent: db.AgentVersion, principal: Principal | None,
                       case: dict[str, Any], tenant_id: str, subject: str) -> None:
    metadata = case.get("interactive_evidence")
    if metadata is None and not enabled(agent):
        return
    if not bounded(agent) or not isinstance(metadata, dict):
        raise HTTPException(409, "interactive baseline incompatible")
    _frozen(metadata)
    from runtime.api.quality_capture import QualityCapture
    from runtime.quality.source_contracts import original_source

    captured = await session.get(QualityCapture, case.get("capture_id"), populate_existing=True)
    if (captured is None or captured.tenant_id != tenant_id or captured.subject != subject
            or captured.agent_id != agent.agent_id or captured.input != case.get("input")
            or captured.expected_output != case.get("expected_output")
            or captured.preview_digest != case.get("capture_digest") or captured.source_digest != case.get("source_digest")
            or captured.source_binding.get("interactive_evidence") != metadata):
        raise HTTPException(409, "interactive capture binding differs")
    await original_source(session, captured.source_run_id, captured.source_digest, captured.input, tenant_id, subject)
    source = await session.get(db.Run, captured.source_run_id, populate_existing=True)
    if source is None:
        raise HTTPException(409, "interactive source unavailable")
    if principal is not None:
        original_agent = await common.authorize_run_agent(session, principal, source)
    else:
        from runtime.quality.report import _owner_access

        if not await _owner_access(session, source, None):
            raise HTTPException(409, "interactive current owner grant unavailable")
        original_agent = agent
        linked = await session.scalar(select(db.DebugAttempt).where(db.DebugAttempt.result["run_id"].as_string() == source.run_id))
        if linked is not None:
            from runtime.draft_execution import agent_from_attempt

            original_agent = agent_from_attempt(linked)
            first = await session.get(db.RunEventRow, (source.run_id, 1))
            if (linked.tenant_id != tenant_id or linked.subject != subject or first is None
                    or first.payload.get("rollout") != "isolated-draft:" + linked.attempt_id
                    or (linked.result or {}).get("snapshot_digest") != linked.snapshot_digest):
                raise HTTPException(409, "interactive private source binding differs")
    rows = list((await session.scalars(select(db.RunEventRow).where(
        db.RunEventRow.run_id == source.run_id).order_by(db.RunEventRow.seq).limit(2001))).all())
    if validate_run(original_agent, captured.input, rows) != metadata:
        raise HTTPException(409, "interactive source evidence changed")
