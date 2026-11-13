"""Private versioned quality datasets from immutable, confirmed captures.

The frozen snapshot contains sanitized capture fields only. It does not copy the
source Run's raw messages, output events, credentials or tool arguments.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

from fastapi import HTTPException
from sqlalchemy import JSON, CursorResult, Integer, String, UniqueConstraint, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from runtime.api.auth import Principal
from runtime.observe import audit
from runtime.quality import common
from runtime.state.db import Base, UTCDateTime

EVALUATOR_VERSION = "quality-exact-text-v1"


class QualityDataset(Base):
    __tablename__ = "t_quality_dataset"
    dataset_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(128))
    agent_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    state: Mapped[str] = mapped_column(String(16), default="draft")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    capture_ids: Mapped[list[str]] = mapped_column(JSON)
    dataset_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    frozen_cases: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))


class QualityDatasetOperation(Base):
    __tablename__ = "t_quality_dataset_operation"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(16))
    request_id: Mapped[str] = mapped_column(String(36))
    request_digest: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("tenant_id", "subject", "action", "request_id", name="uq_quality_dataset_request"),)


def view(row: QualityDataset) -> dict[str, Any]:
    return {
        "dataset_id": row.dataset_id,
        "agent_id": row.agent_id,
        "owner": row.subject,
        "state": row.state,
        "revision": row.revision,
        "name": row.name,
        "capture_ids": row.capture_ids,
        "dataset_digest": row.dataset_digest,
        "created_at": row.created_at.isoformat(),
    }


async def owned(session: AsyncSession, dataset_id: str, principal: Principal) -> QualityDataset:
    common.human(principal)
    row = await session.get(QualityDataset, dataset_id, populate_existing=True)
    if row is None or row.tenant_id != principal.tenant_id or row.subject != principal.subject:
        raise HTTPException(404, "quality dataset unavailable")
    await common.authorize_agent(session, principal, row.agent_id)
    return row


def operation_id(principal: Principal, action: str, request_id: str) -> str:
    return common.digest(["quality-dataset-operation-v1", principal.tenant_id, principal.subject, action, request_id])


async def replay(
    session: AsyncSession, principal: Principal, action: str, request_id: str, payload: dict[str, Any]
) -> dict[str, Any] | None:
    row = await session.get(QualityDatasetOperation, operation_id(principal, action, request_id))
    if row is None:
        return None
    if row.request_digest != common.digest(payload):
        raise HTTPException(409, "quality dataset request binding mismatch")
    return row.result


def record(
    session: AsyncSession, principal: Principal, action: str, request_id: str, payload: dict[str, Any], result: dict[str, Any]
) -> None:
    session.add(
        QualityDatasetOperation(
            id=operation_id(principal, action, request_id),
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            action=action,
            request_id=request_id,
            request_digest=common.digest(payload),
            result=result,
        )
    )
    session.add(
        audit.entry(
            principal,
            "quality.dataset." + action,
            "dataset:" + result["dataset_id"],
            "ok",
            detail={
                "request_id": request_id,
                "revision": result["revision"],
                "dataset_digest": result["dataset_digest"],
                "request_digest": common.digest(payload),
            },
        )
    )


async def captures(session: AsyncSession, principal: Principal, agent_id: str, capture_ids: list[str]) -> list[dict[str, Any]]:
    # Imported lazily: capture and dataset APIs have independent router lifecycles.
    from runtime.api.quality_capture import QualityCapture

    if len(capture_ids) > 100 or len(set(capture_ids)) != len(capture_ids):
        raise HTTPException(422, "invalid quality capture selection")
    if not capture_ids:
        return []
    rows = (await session.scalars(select(QualityCapture).where(QualityCapture.capture_id.in_(capture_ids)))).all()
    by_id = {row.capture_id: row for row in rows}
    result = []
    for capture_id in sorted(capture_ids):
        row = by_id.get(capture_id)
        if row is None or row.tenant_id != principal.tenant_id or row.subject != principal.subject or row.agent_id != agent_id:
            raise HTTPException(404, "quality capture unavailable")
        case = {
            "case_id": row.capture_id,
            "capture_id": row.capture_id,
            "capture_digest": row.preview_digest,
            "source_digest": row.source_digest,
            "input": row.input,
            "expected_output": row.expected_output,
            "redaction_policy_version": row.redaction_policy_version,
        }
        if any(key in row.source_binding for key in ("rag_evidence", "tool_evidence", "attachment_evidence", "local_generation_evidence",
                    "interactive_evidence", "write_evidence")):
            from runtime.api.quality_capture import current_rag_capture

            await current_rag_capture(session, row, principal)
            for key in ("rag_evidence", "tool_evidence", "attachment_evidence", "local_generation_evidence",
                    "interactive_evidence", "write_evidence"):
                if key in row.source_binding:
                    case[key] = row.source_binding[key]
        result.append(case)
    return result


def frozen_digest(row: QualityDataset, cases: list[dict[str, Any]]) -> str:
    return common.digest(
        {
            "schema_version": 1,
            "tenant_id": row.tenant_id,
            "owner": row.subject,
            "agent_id": row.agent_id,
            "evaluator_version": EVALUATOR_VERSION,
            "cases": cases,
        }
    )


async def change(session: AsyncSession, row: QualityDataset, expected_revision: int, **values: Any) -> None:
    result = await session.execute(
        update(QualityDataset)
        .where(QualityDataset.dataset_id == row.dataset_id, QualityDataset.revision == expected_revision, QualityDataset.state == "draft")
        .values(**values, revision=expected_revision + 1)
        .execution_options(synchronize_session=False)
    )
    if cast(CursorResult[Any], result).rowcount != 1:
        raise HTTPException(409, "quality dataset revision or state changed")
    await session.refresh(row)
