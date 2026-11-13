"""Locked offline generation provenance and reference consistency, not factual truth."""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from runtime.api.auth import Principal
from runtime.execution import local_generation as execution
from runtime.quality import common
from runtime.state import db

SCOPE = "local-standalone-generation-reference-v1"
SCHEMA = "quality-local-standalone-generation-v1"


def rules(agent: db.AgentVersion) -> dict[str, Any] | None:
    if not execution.enabled(agent):
        return None
    try:
        execution.validate(agent)
        config = execution.config_of(agent)
    except execution.LocalGenerationError as exc:
        raise HTTPException(409, "local generation quality model unavailable") from exc
    assert config is not None
    return {**config, "comparison": "exact-final-text-and-bound-fresh-inference", "unknown": "reject",
            "semantic_claim": "reference-consistency-only-not-factual-correctness"}


def validate_run(agent: db.AgentVersion, text: str, events: list[Any]) -> dict[str, Any] | None:
    policy = rules(agent)
    if policy is None:
        if any(isinstance(e.payload.get("local_generation"), dict) for e in events if e.type == "model.request"):
            raise HTTPException(409, "unexpected standalone model evidence")
        return None
    try:
        expected = execution.evidence(agent, [{"role": "user", "content": text}])
    except execution.LocalGenerationError as exc:
        raise HTTPException(409, "local generation input unavailable") from exc
    requests = [e for e in events if e.type == "model.request"]
    answers = [e for e in events if e.type == "model.response"]
    if len(requests) != 1 or len(answers) != 1 or requests[0].seq >= answers[0].seq:
        raise HTTPException(409, "single fresh standalone inference required")
    manifest = execution.validate(agent)
    assert manifest is not None
    answer = answers[0].payload
    usage = answer.get("usage")
    if (requests[0].payload.get("local_generation") != expected or not isinstance(usage, dict)
            or any(type(usage.get(key)) is not int or usage[key] <= 0 for key in ("input_tokens", "output_tokens"))
            or usage.get("model") != manifest["model_id"]
            or usage["input_tokens"] + 256 >= 2048 or usage["output_tokens"] >= 256
            or not isinstance(answer.get("text"), str) or not answer["text"].strip()
            or any(e.type.startswith(("rag.", "tool.", "input.", "approval.")) or e.type in {"run.error", "context.compacted"}
                   or e.payload.get("data_class", "public") != "public" or e.payload.get("taint")
                   or e.payload.get("thinking") or e.payload.get("reasoning") for e in events)):
        raise HTTPException(409, "standalone inference evidence invalid or unsupported")
    return {**expected, "schema": SCHEMA, "execution_schema": execution.SCHEMA, "answer_sha256": common.digest(answer["text"]),
            "input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"]}


def stable(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    return {key: item for key, item in value.items() if key not in {"answer_sha256", "input_tokens", "output_tokens"}}


async def recheck_case(session: AsyncSession, agent: db.AgentVersion, principal: Principal | None,
                       case: dict[str, Any], tenant_id: str, subject: str) -> None:
    enabled = execution.enabled(agent)
    metadata = case.get("local_generation_evidence")
    if not enabled and metadata is None:
        return
    if not enabled or not isinstance(metadata, dict):
        raise HTTPException(409, "standalone baseline incompatible")
    rules(agent)
    expected = execution.evidence(agent, [{"role": "user", "content": case["input"]}])
    if stable(metadata) != {**expected, "schema": SCHEMA, "execution_schema": execution.SCHEMA}:
        raise HTTPException(409, "standalone baseline model or prompt differs")
    from runtime.api.quality_capture import QualityCapture
    from runtime.quality.source_contracts import original_source

    captured = await session.get(QualityCapture, case.get("capture_id"), populate_existing=True)
    if (captured is None or captured.tenant_id != tenant_id or captured.subject != subject
            or captured.input != case.get("input") or captured.expected_output != case.get("expected_output")
            or captured.preview_digest != case.get("capture_digest") or captured.source_digest != case.get("source_digest")
            or captured.source_binding.get("local_generation_evidence") != metadata):
        raise HTTPException(409, "standalone capture binding differs")
    await original_source(session, captured.source_run_id, captured.source_digest, captured.input, tenant_id, subject)
    source = await session.get(db.Run, captured.source_run_id, populate_existing=True)
    if source is None:
        raise HTTPException(409, "standalone source unavailable")
    if principal is not None:
        original_agent = await common.authorize_run_agent(session, principal, source)
    else:
        # Never synthesize a user/JWT from a management request.
        from runtime.quality.report import _owner_access
        if not await _owner_access(session, source, None):
            raise HTTPException(409, "standalone current owner grant unavailable")
        original_agent = agent
        linked = await session.scalar(select(db.DebugAttempt).where(db.DebugAttempt.result["run_id"].as_string() == source.run_id))
        if linked is not None:
            from runtime.draft_execution import agent_from_attempt
            original_agent = agent_from_attempt(linked)
    events = list((await session.scalars(select(db.RunEventRow).where(
        db.RunEventRow.run_id == source.run_id).order_by(db.RunEventRow.seq).limit(2001))).all())
    if validate_run(original_agent, captured.input, events) != metadata:
        raise HTTPException(409, "standalone source model evidence changed")
