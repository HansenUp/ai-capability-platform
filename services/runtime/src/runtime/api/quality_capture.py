"""Owner-confirmed, bounded public-text captures; previews never persist."""

from __future__ import annotations

import hmac
import re
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import JSON, String, Text, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from runtime.api.auth import Principal, current_principal
from runtime.config import settings
from runtime.guard.hooks import PII_PATTERNS, redact_text
from runtime.loop.toolbroker import hmac_json
from runtime.model_versions import _model_path
from runtime.quality import attachment_evidence, common, governed_replay, local_generation, tool_evidence
from runtime.quality.routes import QualityRoute
from runtime.rag import quality as rag_quality
from runtime.run.invariant import message_hash
from runtime.state import db

POLICY = "public-text-pii-v1"
MAX_EVENTS = 2000
MAX_TEXT = 16000


router = APIRouter(prefix="/v1/quality", route_class=QualityRoute)


class QualityCapture(db.Base):
    __tablename__ = "t_quality_capture"
    capture_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(128))
    agent_id: Mapped[str] = mapped_column(String(64))
    source_run_id: Mapped[str] = mapped_column(String(40))
    source_binding: Mapped[dict[str, Any]] = mapped_column(JSON)
    source_digest: Mapped[str] = mapped_column(String(64))
    preview_digest: Mapped[str] = mapped_column(String(64))
    redaction_policy_version: Mapped[str] = mapped_column(String(64))
    fields: Mapped[list[str]] = mapped_column(JSON)
    input: Mapped[str] = mapped_column(Text)
    expected_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_id: Mapped[str] = mapped_column(String(36))
    request_digest: Mapped[str] = mapped_column(String(64))
    request_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(db.UTCDateTime, default=db._now)
    __table_args__ = (UniqueConstraint("tenant_id", "subject", "request_id", name="uq_quality_capture_request"),)


class PreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    fields: list[Literal["input", "output"]] = Field(min_length=1, max_length=2)
    expected_last_seq: int = Field(ge=1, le=MAX_EVENTS)

    @field_validator("fields")
    @classmethod
    def valid_fields(cls, value: list[str]) -> list[str]:
        if "input" not in value or len(value) != len(set(value)):
            raise ValueError("invalid fields")
        return sorted(value)


class ConfirmBody(PreviewBody):
    request_id: Annotated[UUID, Field(strict=False)]
    preview_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    consent: Literal[True]

    @field_validator("consent", mode="before")
    @classmethod
    def explicit_consent(cls, value: Any) -> Any:
        if value is not True:
            raise ValueError("explicit consent required")
        return value


def clean(text: str) -> str:
    if not text.strip() or len(text) > MAX_TEXT or any(ord(c) < 32 and c not in "\n\r\t" for c in text):
        raise HTTPException(409, "source text is outside capture policy")
    if re.search(r"(?i)(bearer\s+|api[_ -]?key|password|secret|-----BEGIN|凭据|密码|密钥)", text):
        raise HTTPException(409, "source text is outside capture policy")
    return redact_text(text, PII_PATTERNS)[0]


async def preview_in(session: AsyncSession, body: PreviewBody, principal: Principal) -> tuple[dict[str, Any], db.Run]:
    common.human(principal)
    run = await session.get(db.Run, body.run_id, populate_existing=True)
    if run is None or run.tenant_id != principal.tenant_id or run.subject != principal.subject:
        raise HTTPException(404, "quality source unavailable")
    agent = await common.authorize_run_agent(session, principal, run)
    if run.state != "completed" or run.last_seq != body.expected_last_seq:
        raise HTTPException(409, "source is not a matching completed Run")
    # Public classification comes from the server snapshot, never from the request.
    if _model_path(agent, settings) != "model_free":
        raise HTTPException(409, "capture policy currently supports model-free public text only")
    cfg = agent.config
    if not isinstance(cfg, dict) or cfg.get("data_class", "public") != "public":
        raise HTTPException(409, "source is outside public-text capture policy")
    local_generation.rules(agent)
    governed = governed_replay.bounded(agent)
    if not governed and (cfg.get("user_input") or "draft_tools" in cfg or "draft_lifecycle" in cfg):
        raise HTTPException(409, "interactive and write-tool quality replay requires an explicit supported policy")
    rag_quality.bounded(agent)
    tools_profile = tool_evidence.bounded(agent)
    if tools_profile and "synthetic_rag" in cfg:
        raise HTTPException(409, "combined tool and RAG quality is unsupported")
    blocked = ("skills", "resource_mounts", "knowledge", "retrieval", "hooks", "discovery", "summaries")
    if not tools_profile and not governed and cfg.get("tools"):
        raise HTTPException(409, "source has unsupported auxiliary context")
    if any(cfg.get(key) for key in blocked) or agent.retrieval_config:
        raise HTTPException(409, "source has unsupported auxiliary context")
    rows = list(
        (
            await session.scalars(
                select(db.RunEventRow).where(db.RunEventRow.run_id == run.run_id).order_by(db.RunEventRow.seq).limit(MAX_EVENTS + 1)
            )
        ).all()
    )
    if len(rows) != run.last_seq or any(row.seq != i for i, row in enumerate(rows, 1)):
        raise HTTPException(409, "source event evidence incomplete")
    if not rows or rows[0].type != "run.created" or sum(e.type == "run.created" for e in rows) != 1:
        raise HTTPException(409, "source creation evidence invalid")
    created = rows[0].payload
    if any(
        created.get(key) != value
        for key, value in {
            "agent_id": run.agent_id,
            "agent_version": run.agent_version,
            "subject": run.subject,
            "model_alias": run.model_alias,
        }.items()
    ):
        raise HTTPException(409, "source creation identity mismatch")
    binding = created.get("quality_source")
    if (
        not isinstance(binding, dict)
        or binding.get("protocol") != common.PROTOCOL
        or type(binding.get("agent_revision")) is not int
        or binding["agent_revision"] < 1
    ):
        raise HTTPException(409, "source provenance unavailable")
    if binding.get("config_digest") != common.config_digest(agent) or binding.get("snapshot_digest") != common.snapshot_digest(agent):
        raise HTTPException(409, "source snapshot changed")
    if (created.get("attachments") or created.get("inherited_taint") or created.get("rollout") == "isolated-evaluation"
            or (governed and str(created.get("rollout", "")).startswith("quality:"))):
        raise HTTPException(409, "source is outside public-text capture policy")
    if any(
        (e.type.startswith(("input.", "approval.")) and not governed)
        or (e.type.startswith("tool.") and not tools_profile and not governed)
        or e.type in {"run.error", "context.compacted"}
        or e.payload.get("data_class", "public") != "public"
        or e.payload.get("taint")
        for e in rows
    ):
        raise HTTPException(409, "source has unsupported or sensitive execution context")
    source_input = await session.get(db.RunInput, run.run_id)
    if (
        source_input is None
        or not isinstance(source_input.messages, list)
        or not all(isinstance(message, dict) for message in source_input.messages)
        or message_hash(source_input.messages) != source_input.fingerprint
        or source_input.fingerprint != created.get("initial_messages_hash")
    ):
        raise HTTPException(409, "source input evidence unavailable")
    if len(source_input.messages) != 1:
        raise HTTPException(409, "source requires a single public user message")
    message = source_input.messages[0]
    if set(message) != {"role", "content"} or message.get("role") != "user" or not isinstance(message.get("content"), str):
        raise HTTPException(409, "source requires plain text input")
    attachments = await attachment_evidence.capture(session, run, principal, source_input.messages)
    tools = await tool_evidence.validate_run(session, agent, principal, rows)
    if attachments is not None and tools is not None:
        raise HTTPException(409, "combined tool and attachment quality is unsupported")
    answers = [e.payload for e in rows if e.type == "model.response"]
    if (
        not answers
        or (len(answers) != 1 and not tools_profile and not governed)
        or len(answers) > 5
        or any(not isinstance(answer.get("text"), str) or answer.get("reasoning") or answer.get("thinking") for answer in answers)
    ):
        raise HTTPException(409, "source final output unavailable")
    answer = answers[-1]["text"]
    governed_fields = await governed_replay.validate_run(session, agent, principal, message["content"], rows, run.tenant_id, run.subject)
    if governed_fields and (attachments is not None or clean(message["content"]) != message["content"] or clean(answer) != answer):
        raise HTTPException(409, "governed source requires unchanged public synthetic text")
    standalone = local_generation.validate_run(agent, message["content"], rows)
    if standalone is not None and (attachments is not None or clean(message["content"]) != message["content"] or clean(answer) != answer):
        raise HTTPException(409, "standalone source requires unchanged public text without attachments")
    rag_evidence = await rag_quality.validate_run(session, agent, principal, message["content"], rows)
    if attachments is not None and rag_evidence is not None:
        raise HTTPException(409, "combined attachment and RAG quality is unsupported")
    if tools is not None and (clean(message["content"]) != message["content"] or clean(answer) != answer):
        raise HTTPException(409, "tool source requires unchanged public synthetic text")
    if rag_evidence is not None and (clean(message["content"]) != message["content"] or clean(answer) != answer):
        # A redacted query or answer cannot be replayed against the same source
        # hashes. Reject before persistence rather than storing unreplayable data.
        raise HTTPException(409, "RAG source requires unchanged public synthetic text")
    source_digest = hmac_json(
        {
            "protocol": "quality-capture-source-v1",
            "run_id": run.run_id,
            "input": source_input.messages,
            "events": [{"seq": e.seq, "type": e.type, "payload": e.payload} for e in rows],
        }
    )
    result: dict[str, Any] = {
        "run_id": run.run_id,
        "source_digest": source_digest,
        "source_last_seq": run.last_seq,
        "redaction_policy_version": POLICY,
        "fields": body.fields,
        "input": message["content"] if attachments is not None else clean(message["content"]),
        "expected_output": clean_attachment_output(answer, message["content"]) if attachments is not None and "output" in body.fields
        else clean(answer) if "output" in body.fields else None,
        "warnings": ["Limited public-text policy; not general secret detection or DLP."],
    }
    result.update(governed_fields)
    if governed_fields:
        result["warnings"].append("Explicit synthetic replay only; each new write child requires a new different-human approval.")
    if standalone is not None:
        result["local_generation_evidence"] = standalone
        result["warnings"].append("Locked local model reference consistency only; not factual correctness or semantic quality.")
    if rag_evidence is not None:
        result["rag_evidence"] = rag_evidence
        result["warnings"].append("Local synthetic keyword retrieval; source hashes and exact answer only, not semantic RAG scoring.")
    if tools is not None:
        result["tool_evidence"] = tools
        result["warnings"].append("Local synthetic read-only tool trace; exact final text and call evidence, not general agent quality.")
    if attachments is not None:
        result["attachment_evidence"] = attachments
        result["warnings"].append("Owner-confirmed synthetic TXT content is retained in frozen input; not general attachment DLP.")
    result["preview_digest"] = hmac_json(
        {"protocol": "quality-capture-preview-v1", "tenant": principal.tenant_id, "subject": principal.subject, "preview": result}
    )
    return result, run


def clean_attachment_output(answer: str, source_input: str) -> str:
    """Do not redact trusted composed-input hashes as if they were phone numbers.

    Only the exact, already validated source input is protected; any additional
    answer text still must pass the unchanged public-text policy.
    """
    remaining = answer.replace(source_input, "validated synthetic attachment context")
    if clean(remaining) != remaining or not answer.strip() or len(answer) > MAX_TEXT:
        raise HTTPException(409, "attachment answer requires unchanged public synthetic text")
    return answer


@router.post("/captures/preview")
async def preview(body: PreviewBody, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with db.SessionLocal() as session:
        result, _ = await preview_in(session, body, principal)
        return result


def capture_view(row: QualityCapture) -> dict[str, Any]:
    return {
        key: getattr(row, key)
        for key in (
            "capture_id",
            "agent_id",
            "source_run_id",
            "source_digest",
            "preview_digest",
            "input",
            "expected_output",
            "redaction_policy_version",
            "created_at",
        )
    } | {key: row.source_binding[key]
         for key in ("tool_evidence", "attachment_evidence", "local_generation_evidence",
                    "interactive_evidence", "write_evidence") if key in row.source_binding}


async def request_bound_view(session: AsyncSession, row: QualityCapture,
                             principal: Principal, include_request_binding: bool) -> dict[str, Any]:
    result = capture_view(row)
    if not include_request_binding:
        return result
    # No reconstruction from the lookup UUID, current UI state or a legacy row.
    try:
        original = ConfirmBody.model_validate(row.request_metadata)
        metadata = original.model_dump(mode="json")
    except (TypeError, ValueError):
        raise HTTPException(409, "original capture request metadata unavailable") from None
    if (metadata != row.request_metadata or common.digest(metadata) != row.request_digest
            or str(original.request_id) != row.request_id or original.run_id != row.source_run_id
            or original.preview_digest != row.preview_digest or original.fields != row.fields):
        raise HTTPException(409, "original capture request metadata changed")
    run = await session.get(db.Run, row.source_run_id, populate_existing=True)
    if (run is None or run.tenant_id != principal.tenant_id or run.subject != principal.subject
            or row.tenant_id != principal.tenant_id or row.subject != principal.subject
            or run.agent_id != row.agent_id or run.state != "completed"
            or run.last_seq != original.expected_last_seq):
        raise HTTPException(409, "original capture request source changed")
    await common.authorize_run_agent(session, principal, run)
    result["request_binding"] = {
        "protocol": "quality-capture-request-binding-v1",
        "request_id": row.request_id, "request_digest": row.request_digest,
        "tenant_id": row.tenant_id, "subject": row.subject,
        "agent_id": row.agent_id, "agent_version": run.agent_version,
        "source_run_id": row.source_run_id, "source_last_seq": original.expected_last_seq,
        "fields": original.fields,
    }
    return result


async def current_rag_capture(session: AsyncSession, row: QualityCapture, principal: Principal) -> None:
    if any(key in row.source_binding for key in ("tool_evidence", "attachment_evidence", "local_generation_evidence",
                    "interactive_evidence", "write_evidence")):
        from runtime.quality import source_contracts

        await source_contracts.original_source(session, row.source_run_id, row.source_digest, row.input, row.tenant_id, row.subject)
    if any(field in row.source_binding for field in governed_replay.FIELDS):
        source = await session.get(db.Run, row.source_run_id, populate_existing=True)
        if source is None:
            raise HTTPException(409, "governed capture source unavailable")
        agent = await common.authorize_run_agent(session, principal, source)
        events = list((await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == source.run_id)
                                            .order_by(db.RunEventRow.seq).limit(MAX_EVENTS + 1))).all())
        actual = await governed_replay.validate_run(session, agent, principal, row.input, events, row.tenant_id, row.subject)
        if any(actual.get(field) != row.source_binding.get(field) for field in governed_replay.FIELDS):
            raise HTTPException(409, "governed capture source changed")
    if "local_generation_evidence" in row.source_binding:
        source = await session.get(db.Run, row.source_run_id, populate_existing=True)
        if source is None:
            raise HTTPException(409, "standalone capture source unavailable")
        agent = await common.authorize_run_agent(session, principal, source)
        events = list((await session.scalars(select(db.RunEventRow).where(
            db.RunEventRow.run_id == source.run_id).order_by(db.RunEventRow.seq).limit(MAX_EVENTS + 1))).all())
        if local_generation.validate_run(agent, row.input, events) != row.source_binding["local_generation_evidence"]:
            raise HTTPException(409, "standalone capture source changed")
    if "attachment_evidence" in row.source_binding:
        await attachment_evidence.recheck(session, principal, row.source_binding["attachment_evidence"], row.input)
    if "tool_evidence" in row.source_binding:
        source = await session.get(db.Run, row.source_run_id, populate_existing=True)
        if source is None or source.state != "completed":
            raise HTTPException(409, "tool capture source unavailable")
        agent = await common.authorize_run_agent(session, principal, source)
        events = list((await session.scalars(select(db.RunEventRow).where(
            db.RunEventRow.run_id == source.run_id
        ).order_by(db.RunEventRow.seq).limit(MAX_EVENTS + 1))).all())
        if len(events) != source.last_seq or any(e.seq != index for index, e in enumerate(events, 1)):
            raise HTTPException(409, "tool capture source events changed")
        current_tools = await tool_evidence.validate_run(session, agent, principal, events)
        if current_tools != row.source_binding["tool_evidence"]:
            raise HTTPException(409, "tool capture source changed")
    if "rag_evidence" not in row.source_binding:
        return
    source = await session.get(db.Run, row.source_run_id)
    if source is None:
        raise HTTPException(409, "RAG capture source unavailable")
    agent = await common.authorize_run_agent(session, principal, source)
    from runtime.rag import generation_policy, retrieval

    reference = retrieval.config_of(agent.config)
    if reference is not None and generation_policy.schema_for(reference) in {
            "local-generative-rag-v5", "local-generative-rag-v6", "local-generative-rag-v7"}:
        if (source.state != "completed" or source.tenant_id != principal.tenant_id
                or source.subject != principal.subject or row.tenant_id != principal.tenant_id
                or row.subject != principal.subject):
            raise HTTPException(409, "RAG capture source unavailable")
        events = list((await session.scalars(select(db.RunEventRow).where(
            db.RunEventRow.run_id == source.run_id).order_by(db.RunEventRow.seq).limit(MAX_EVENTS + 1))).all())
        if len(events) != source.last_seq or any(event.seq != index for index, event in enumerate(events, 1)):
            raise HTTPException(409, "RAG capture source events changed")
        # Validate the original actual answer. Revalidation must not generate a second answer.
        actual = await rag_quality.validate_run(session, agent, principal, row.input, events)
        if actual != row.source_binding["rag_evidence"]:
            raise HTTPException(409, "RAG capture source changed")
        return
    current = await rag_quality.expected(session, agent, principal, row.input)
    if current is None:
        raise HTTPException(409, "RAG capture source changed")
    payload = current.payload()
    if rag_quality.evaluation_config(agent) is not None:
        payload["quality_evaluation"] = await rag_quality.assess(agent, row.input, current.answer, current.citations)
        await rag_quality.recheck(agent, principal, row.input)
    if rag_quality.metadata(payload) != row.source_binding["rag_evidence"]:
        raise HTTPException(409, "RAG capture source changed")


@router.post("/captures")
async def confirm(body: ConfirmBody, principal: Principal = Depends(current_principal),
                  include_request_binding: bool = False) -> dict[str, Any]:
    common.human(principal)
    request_digest = common.digest(body.model_dump(mode="json"))
    async with db.SessionLocal() as session:
        query = select(QualityCapture).where(
            QualityCapture.tenant_id == principal.tenant_id,
            QualityCapture.subject == principal.subject,
            QualityCapture.request_id == str(body.request_id),
        )
        existing = await session.scalar(query)
        if existing:
            await common.authorize_agent(session, principal, existing.agent_id)
            if existing.request_digest != request_digest:
                raise HTTPException(409, "capture request key payload mismatch")
            await current_rag_capture(session, existing, principal)
            return await request_bound_view(session, existing, principal, include_request_binding)
        result, run = await preview_in(session, body, principal)
        if not hmac.compare_digest(body.preview_digest, result["preview_digest"]):
            raise HTTPException(409, "capture preview changed")
        first = await session.get(db.RunEventRow, (run.run_id, 1))
        if first is None:
            raise HTTPException(409, "source creation evidence unavailable")
        row = QualityCapture(
            capture_id=str(uuid4()),
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            agent_id=run.agent_id,
            source_run_id=run.run_id,
            source_binding=first.payload["quality_source"] | {
                key: result[key]
                for key in ("rag_evidence", "tool_evidence", "attachment_evidence", "local_generation_evidence",
                    "interactive_evidence", "write_evidence") if key in result
            },
            source_digest=result["source_digest"],
            preview_digest=result["preview_digest"],
            redaction_policy_version=POLICY,
            fields=body.fields,
            input=result["input"],
            expected_output=result["expected_output"],
            request_id=str(body.request_id),
            request_digest=request_digest,
            request_metadata=body.model_dump(mode="json"),
        )
        session.add(row)
        session.add(
            db.Audit(
                actor=principal.subject,
                act=principal.actor,
                tenant_id=principal.tenant_id,
                auth_method=principal.auth_method,
                action="quality.capture.confirm",
                object=f"capture:{row.capture_id}",
                result="confirmed",
                detail={"source_run_id": run.run_id, "policy": POLICY, "preview_digest": result["preview_digest"]},
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            existing = await session.scalar(query)
            if existing is None or existing.request_digest != request_digest:
                raise HTTPException(409, "capture request conflict") from None
            await common.authorize_agent(session, principal, existing.agent_id)
            await current_rag_capture(session, existing, principal)
            return await request_bound_view(session, existing, principal, include_request_binding)
        await current_rag_capture(session, row, principal)
        return await request_bound_view(session, row, principal, include_request_binding)


@router.get("/captures/by-request/{request_id}")
async def capture_by_request(request_id: UUID, principal: Principal = Depends(current_principal),
                             include_request_binding: bool = False) -> dict[str, Any]:
    """Recover a known confirmation receipt without creating or replaying work."""
    common.human(principal)
    async with db.SessionLocal() as session:
        row = await session.scalar(
            select(QualityCapture).where(
                QualityCapture.tenant_id == principal.tenant_id,
                QualityCapture.subject == principal.subject,
                QualityCapture.request_id == str(request_id),
            )
        )
        if row is None:
            raise HTTPException(404, "quality capture unavailable")
        await common.authorize_agent(session, principal, row.agent_id)
        await current_rag_capture(session, row, principal)
        return await request_bound_view(session, row, principal, include_request_binding)
