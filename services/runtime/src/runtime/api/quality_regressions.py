"""Explicit one-shot regression execution and read-only recovery receipts."""

from __future__ import annotations

import asyncio
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import CursorResult, select, update
from sqlalchemy.exc import IntegrityError

from runtime import credentials
from runtime.api import messages, workbench
from runtime.api.auth import Principal, current_principal
from runtime.execution import quality_replay, selected_admission_v1
from runtime.execution.concurrency import ConcurrencyLimitExceeded
from runtime.loop import runner
from runtime.observe import audit
from runtime.quality import common, datasets, regression, source_contracts
from runtime.quality.routes import QualityRoute
from runtime.run.invariant import message_hash
from runtime.state import db

router = APIRouter(prefix="/v1/quality/regressions", route_class=QualityRoute, tags=["Quality regressions"])

# Mandatory rejection audit trail (B3 adjudication C-SEL-12, compensation R3).
# Every selected-admission rejection on the regression paths writes one row to the
# existing ``t_audit`` table (no new migration). Rows are written unconditionally —
# never behind a flag and never only after a regression row was created — because
# a zero-row start-level rejection must not be a silent rejection.
DENIAL_ACTION = "quality.regression.admission_denied"
DENIAL_PROTOCOL = "quality-admission-denied-v1"


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    dataset_id: UUID
    agent_id: str = Field(min_length=1, max_length=64)
    agent_version: str = Field(min_length=1, max_length=32)
    expected_config_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    consent: Literal[True]

    @field_validator("consent", mode="before")
    @classmethod
    def explicit_consent(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("explicit consent required")
        return True


def _denial_detail(
    reason_code: str,
    agent: db.AgentVersion | None,
    principal: Principal,
    *,
    stage: str,
    request_id: str | None = None,
    dataset_id: str | None = None,
    regression_id: str | None = None,
) -> dict[str, Any]:
    """Binding + reason payload of one selected-admission rejection.

    Digests are computed only from what is actually known at the rejection point:
    ``config_digest``/``snapshot_digest`` come from the loaded AgentVersion, while
    ``catalog_digest`` is absent because a rejected admission never issued a
    receipt (recorded as null plus the reason, never invented).
    """
    detail: dict[str, Any] = {
        "protocol": DENIAL_PROTOCOL,
        "reason_code": reason_code,
        "stage": stage,  # "start" (before any row) | "child" (before any dispatch)
        "purpose": "regression_child",
        "tenant_id": principal.tenant_id,
        "subject": principal.subject,
        # start: nothing was created. child: only this request's own parent/child
        # rows exist; no Run, RunEvent, ToolOperation or model dispatch does.
        "zero_side_effects": stage == "start",
        "zero_execution_side_effects": True,
        "side_effects": "none" if stage == "start" else "quality_regression_parent_and_children_rows_only",
        "catalog_digest": None,
        "catalog_digest_unavailable": "admission rejected before any receipt was issued",
    }
    if agent is not None:
        detail["agent_id"] = agent.agent_id
        detail["agent_version"] = agent.version
        detail["config_digest"] = common.config_digest(agent)
        detail["snapshot_digest"] = common.snapshot_digest(agent)
    if request_id is not None:
        detail["request_id"] = request_id
    if dataset_id is not None:
        detail["dataset_id"] = dataset_id
    if regression_id is not None:
        detail["regression_id"] = regression_id
    return detail


def _denial_entry(principal: Principal, detail: dict[str, Any]) -> db.Audit:
    """Audit row for a rejection; object stays ``agent:<id>@<version>`` so one query
    finds every denial for a candidate regardless of the rejection stage."""
    agent_id = detail.get("agent_id")
    version = detail.get("agent_version")
    object_ = f"agent:{agent_id}@{version}" if agent_id and version else "quality:regression"
    return audit.entry(principal, DENIAL_ACTION, object_, "denied", detail=detail)


async def status(regression_id: str, new_status: str) -> None:
    async with db.SessionLocal() as session:
        await session.execute(
            update(regression.QualityRegression)
            .where(
                regression.QualityRegression.regression_id == regression_id,
                regression.QualityRegression.status == "EXECUTING",
            )
            .values(status=new_status, revision=regression.QualityRegression.revision + 1)
        )
        await session.commit()


async def observed(regression_id: str, principal: Principal) -> dict[str, Any]:
    async with db.SessionLocal() as session:
        return await regression.view(session, await regression.owned(session, regression_id, principal), principal)


async def denied(
    regression_id: str,
    code: str,
    *,
    principal: Principal,
    detail: dict[str, Any],
) -> None:
    """Explicit denied terminal for a rejected child dispatch (frozen C-SEL-12).

    No child Run, RunEvent, ToolOperation or model dispatch exists at this point.
    Every unclaimed child moves off RESERVED to a stable ``DENIED_<CODE>`` receipt
    (never silently left RESERVED/STARTING), and the parent becomes an explicit
    terminal: REJECTED_NO_EFFECT when no child Run exists, STOPPED_PARTIAL when an
    earlier child already produced one. ``report.build`` refuses any non-COMPLETED
    evidence, so a denied child can never be counted as a pass or dilute a rate.

    The rejection audit row (``code`` + binding digests, see ``_denial_detail``) is
    committed in the same transaction as the DENIED terminal, so this path can be
    neither terminal-without-trail nor trail-without-terminal.
    """
    async with db.SessionLocal() as session:
        existing = await session.scalar(
            select(db.Run.run_id)
            .join(regression.QualityRegressionChild, regression.QualityRegressionChild.run_id == db.Run.run_id)
            .where(regression.QualityRegressionChild.regression_id == regression_id)
            .limit(1)
        )
        await session.execute(
            update(regression.QualityRegressionChild)
            .where(
                regression.QualityRegressionChild.regression_id == regression_id,
                regression.QualityRegressionChild.state == "RESERVED",
            )
            .values(state="DENIED_" + code)
        )
        await session.execute(
            update(regression.QualityRegression)
            .where(
                regression.QualityRegression.regression_id == regression_id,
                regression.QualityRegression.status == "EXECUTING",
            )
            .values(
                status="STOPPED_PARTIAL" if existing else "REJECTED_NO_EFFECT",
                revision=regression.QualityRegression.revision + 1,
            )
        )
        session.add(_denial_entry(principal, detail=detail))
        await session.commit()


async def execute(regression_id: str, principal: Principal) -> None:
    """Called only after this request atomically created the parent and children."""
    async with db.SessionLocal() as session:
        child_ids = list(
            (
                await session.scalars(
                    select(regression.QualityRegressionChild.id)
                    .where(regression.QualityRegressionChild.regression_id == regression_id)
                    .order_by(regression.QualityRegressionChild.case_id)
                )
            ).all()
        )
    for child_id in child_ids:
        current_agent: db.AgentVersion | None = None
        try:
            async with db.SessionLocal() as session:
                row = await regression.owned(session, regression_id, principal)
                if row.status != "EXECUTING":
                    return
                # Candidate binding and fresh selected admission precede any
                # parent revision advance and child claim (frozen C-SEL-12).
                # Admission names come from the persisted AgentVersion row.
                agent, _ = await messages._load_agent(row.agent_id, row.agent_version, row.tenant_id, row.subject, principal=principal)
                current_agent = agent
                regression.bounded(agent)
                if (
                    common.config_digest(agent) != row.binding["config_digest"]
                    or common.snapshot_digest(agent) != row.binding["snapshot_digest"]
                ):
                    raise HTTPException(409, "quality candidate changed")
                child = await session.get(regression.QualityRegressionChild, child_id)
                if child is None:
                    raise HTTPException(409, "quality child unavailable")
                if quality_replay.enabled(agent) and child.state == "completed":
                    continue
                if quality_replay.enabled(agent) and child.state != "RESERVED":
                    return
                await selected_admission_v1.admit_run(agent, principal, purpose="regression_child")
                parent_claim = await session.execute(
                    update(regression.QualityRegression)
                    .where(regression.QualityRegression.regression_id == regression_id, regression.QualityRegression.status == "EXECUTING")
                    .values(revision=regression.QualityRegression.revision + 1)
                )
                if cast(CursorResult[Any], parent_claim).rowcount != 1:
                    return
                dataset = await datasets.owned(session, row.dataset_id, principal)
                if dataset.dataset_digest != row.binding["dataset_digest"] or not dataset.frozen_cases:
                    raise HTTPException(409, "quality dataset binding changed")
                claim = await session.execute(
                    update(regression.QualityRegressionChild)
                    .where(
                        regression.QualityRegressionChild.id == child_id,
                        regression.QualityRegressionChild.state == "RESERVED",
                    )
                    .values(state="STARTING")
                )
                if cast(CursorResult[Any], claim).rowcount != 1:
                    raise HTTPException(409, "quality child already claimed")
                case = next(case for case in dataset.frozen_cases if case["case_id"] == child.case_id)
                await source_contracts.recheck_case(
                    session, agent, principal, case, tenant_id=row.tenant_id, subject=row.subject
                )
                inputs = [{"role": "user", "content": case["input"]}]
                await runner.persist_run(
                    session,
                    agent,
                    principal.subject,
                    regression_id,
                    actor=principal.actor,
                    rollout="quality:" + child.binding_digest,
                    initial_messages=inputs,
                    run_id=child.run_id,
                    durable=False,
                )
                # Persist the same authoritative initial input without enabling a
                # worker/reaper replay path for this one-shot evaluation.
                session.add(db.RunInput(run_id=child.run_id, messages=inputs, fingerprint=message_hash(inputs)))
                run_id = child.run_id
                await session.commit()
            if quality_replay.enabled(agent):
                await quality_replay.start(run_id, agent, inputs, principal, case)
            else:
                async for _ in runner.drive(
                    run_id,
                    agent,
                    principal.subject,
                    inputs,
                    credential=principal.token,
                    credential_expires_at=credentials.token_expiry(principal.token or ""),
                ):
                    pass
            async with db.SessionLocal() as session:
                run = await session.get(db.Run, run_id)
                await session.execute(
                    update(regression.QualityRegressionChild)
                    .where(regression.QualityRegressionChild.id == child_id)
                    .values(state=run.state if run else "UNKNOWN")
                )
                await session.commit()
                if quality_replay.enabled(agent) and run is not None and run.state == "auth-required":
                    return
                if run is None or run.state != "completed":
                    await status(regression_id, "STOPPED_PARTIAL" if run else "UNKNOWN")
                    return
        except ConcurrencyLimitExceeded:
            async with db.SessionLocal() as session:
                existing_runs = await session.scalar(
                    select(db.Run.run_id)
                    .join(regression.QualityRegressionChild, regression.QualityRegressionChild.run_id == db.Run.run_id)
                    .where(regression.QualityRegressionChild.regression_id == regression_id)
                    .limit(1)
                )
            await status(regression_id, "STOPPED_PARTIAL" if existing_runs else "REJECTED_NO_EFFECT")
            return
        except asyncio.CancelledError:
            await asyncio.shield(status(regression_id, "UNKNOWN"))
            raise
        except selected_admission_v1.AdmissionRejected as rejection:
            # Explicit denied terminal instead of the generic UNKNOWN: nothing was
            # dispatched, so this must not look like an uncertain execution. The
            # rejection trail is written inside ``denied`` with the same commit.
            await denied(
                regression_id,
                rejection.code,
                principal=principal,
                detail=_denial_detail(
                    rejection.code, current_agent, principal, stage="child", regression_id=regression_id
                ),
            )
            return
        except Exception:
            # The source of uncertainty is intentionally not disclosed. No retry,
            # new child, background dispatch or speculative no-effect claim.
            await status(regression_id, "UNKNOWN")
            return
    await status(regression_id, "COMPLETED")


@router.post("")
async def start(body: Start, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    common.human(principal)
    payload = body.model_dump(mode="json")
    request_digest = common.digest(payload)
    query = select(regression.QualityRegression).where(
        regression.QualityRegression.tenant_id == principal.tenant_id,
        regression.QualityRegression.subject == principal.subject,
        regression.QualityRegression.request_id == str(body.request_id),
    )
    try:
        async with db.SessionLocal() as session:
            await workbench.lock_scope(
                session, common.digest(["quality-regression-scope-v1", principal.tenant_id, principal.subject, body.agent_id])
            )
            existing = await session.scalar(query)
            if existing:
                await regression.owned(session, existing.regression_id, principal)
                if existing.request_digest != request_digest:
                    raise HTTPException(409, "quality regression request binding mismatch")
                return await regression.view(session, existing, principal)
            dataset = await datasets.owned(session, str(body.dataset_id), principal)
            if dataset.agent_id != body.agent_id or dataset.state != "frozen" or not dataset.frozen_cases:
                raise HTTPException(409, "frozen same-Agent quality dataset required")
            if datasets.frozen_digest(dataset, dataset.frozen_cases) != dataset.dataset_digest:
                raise HTTPException(409, "quality dataset evidence invalid")
            # Serialize new request keys on this immutable dataset. A new UUID
            # cannot bypass an uncertain or currently executing parent.
            await session.execute(
                update(datasets.QualityDataset)
                .where(datasets.QualityDataset.dataset_id == dataset.dataset_id)
                .values(revision=datasets.QualityDataset.revision)
            )
            existing = await session.scalar(query)
            if existing is not None:
                if existing.request_digest != request_digest:
                    raise HTTPException(409, "quality regression request binding mismatch")
                return await regression.view(session, existing, principal)
            active = await session.scalar(
                select(regression.QualityRegression.regression_id)
                .where(
                    regression.QualityRegression.tenant_id == principal.tenant_id,
                    regression.QualityRegression.subject == principal.subject,
                    regression.QualityRegression.agent_id == body.agent_id,
                    regression.QualityRegression.status.in_(("EXECUTING", "UNKNOWN", "CANCEL_REQUESTED")),
                )
                .limit(1)
            )
            if active:
                raise HTTPException(409, "prior quality regression requires read-only recovery or cancellation")
            agent, _ = await messages._load_agent(
                body.agent_id, body.agent_version, principal.tenant_id, principal.subject, principal=principal
            )
            regression.bounded(agent)
            if common.config_digest(agent) != body.expected_config_digest:
                raise HTTPException(409, "quality candidate configuration changed")
            # Fresh selected admission before the parent/children rows exist
            # (frozen C-SEL-12): a revocation returns 403/409 with its reason code
            # and leaves no regression, child Run, event, operation or dispatch.
            # It also precedes source_contracts.recheck_case, which stays a source
            # evidence re-check and is never treated as admission.
            try:
                await selected_admission_v1.admit_run(agent, principal, purpose="regression_child")
            except selected_admission_v1.AdmissionRejected as rejection:
                # Mandatory audit compensation (frozen C-SEL-12 R3): the earliest
                # rejection point creates no regression row, so this audit row is
                # the only durable trace. It is written unconditionally in the
                # request's own (otherwise empty) transaction, then the stable-code
                # rejection is re-raised unchanged — never swallowed, never turned
                # into a generic 500.
                session.add(
                    _denial_entry(
                        principal,
                        detail=_denial_detail(
                            rejection.code,
                            agent,
                            principal,
                            stage="start",
                            request_id=str(body.request_id),
                            dataset_id=dataset.dataset_id,
                        ),
                    )
                )
                await session.commit()
                raise
            for case in dataset.frozen_cases:
                await source_contracts.recheck_case(
                    session, agent, principal, case, tenant_id=principal.tenant_id, subject=principal.subject
                )
            from runtime.quality import report

            binding = {
                "tenant_id": principal.tenant_id,
                "owner": principal.subject,
                "agent_id": agent.agent_id,
                "agent_version": agent.version,
                "config_digest": common.config_digest(agent),
                "snapshot_digest": common.snapshot_digest(agent),
                "dataset_id": dataset.dataset_id,
                "dataset_revision": dataset.revision,
                "dataset_digest": dataset.dataset_digest,
                "evaluator_version": regression.EVALUATOR_VERSION,
                "policy_digest": common.digest(report.policy(agent, dataset.frozen_cases)),
                "execution_policy_digest": common.digest(regression.POLICY),
            }
            row = regression.QualityRegression(
                regression_id=str(uuid4()),
                tenant_id=principal.tenant_id,
                subject=principal.subject,
                agent_id=agent.agent_id,
                agent_version=agent.version,
                dataset_id=dataset.dataset_id,
                request_id=str(body.request_id),
                request_digest=request_digest,
                binding=binding,
                status="EXECUTING",
                revision=1,
            )
            session.add(row)
            await session.flush()
            for case in dataset.frozen_cases:
                session.add(
                    regression.QualityRegressionChild(
                        regression_id=row.regression_id,
                        case_id=case["case_id"],
                        run_id="run_" + uuid4().hex[:20],
                        binding_digest=regression.case_binding(row, case["case_id"]),
                    )
                )
            session.add(
                audit.entry(
                    principal,
                    "quality.regression.start",
                    "regression:" + row.regression_id,
                    "accepted",
                    detail={"request_id": str(body.request_id), "request_digest": request_digest, "binding_digest": common.digest(binding)},
                )
            )
            regression_id = row.regression_id
            await session.commit()
    except IntegrityError:
        async with db.SessionLocal() as session:
            existing = await session.scalar(query)
            if existing is None or existing.request_digest != request_digest:
                raise HTTPException(409, "quality regression concurrent request conflict") from None
            await regression.owned(session, existing.regression_id, principal)
            return await regression.view(session, existing, principal)
    await execute(regression_id, principal)
    return await observed(regression_id, principal)


@router.get("/by-request/{request_id}")
async def by_request(request_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    common.human(principal)
    async with db.SessionLocal() as session:
        row = await session.scalar(
            select(regression.QualityRegression).where(
                regression.QualityRegression.tenant_id == principal.tenant_id,
                regression.QualityRegression.subject == principal.subject,
                regression.QualityRegression.request_id == str(request_id),
            )
        )
        if row is None:
            raise HTTPException(404, "quality regression unavailable")
        await regression.owned(session, row.regression_id, principal)
        return await regression.view(session, row, principal)


@router.get("/admission-denials")
async def admission_denials(
    agent_id: str | None = None,
    limit: int = 20,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    """Read-only rejection trail of this owner (frozen C-SEL-12 R3).

    Serves the ``quality.regression.admission_denied`` rows written by the start
    and child rejection paths, including zero-row start-level rejections that have
    no regression row to read. Declared before ``/{regression_id}`` so the literal
    path is never parsed as a UUID.
    """
    query = select(db.Audit).where(
        db.Audit.tenant_id == principal.tenant_id,
        db.Audit.actor == principal.subject,
        db.Audit.action == DENIAL_ACTION,
    )
    if agent_id is not None:
        query = query.where(db.Audit.object.like(f"agent:{agent_id}@%"))
    async with db.SessionLocal() as session:
        rows = list(
            (
                await session.scalars(query.order_by(db.Audit.id.desc()).limit(max(1, min(limit, 200))))
            ).all()
        )
    return {
        "protocol": DENIAL_PROTOCOL,
        "action": DENIAL_ACTION,
        "order": "newest_first",
        "items": [
            {
                "id": row.id,
                "ts": row.ts.isoformat(),
                "tenant_id": row.tenant_id,
                "subject": row.actor,
                "action": row.action,
                "object": row.object,
                "result": row.result,
                "detail": row.detail,
            }
            for row in rows
        ],
    }


@router.get("/{regression_id}")
async def get(regression_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    return await observed(str(regression_id), principal)


@router.post("/{regression_id}/cancel")
async def cancel(regression_id: UUID, request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with db.SessionLocal() as session:
        row = await regression.owned(session, str(regression_id), principal)
        if row.status in {"COMPLETED", "CANCELLED", "REJECTED_NO_EFFECT"}:
            return await regression.view(session, row, principal)
        await session.execute(
            update(regression.QualityRegression)
            .where(regression.QualityRegression.regression_id == str(regression_id))
            .values(status="CANCEL_REQUESTED", revision=regression.QualityRegression.revision + 1)
        )
        run_ids = list(
            (
                await session.scalars(
                    select(regression.QualityRegressionChild.run_id).where(
                        regression.QualityRegressionChild.regression_id == str(regression_id)
                    )
                )
            ).all()
        )
        session.add(audit.entry(principal, "quality.regression.cancel", "regression:" + str(regression_id), "requested"))
        await session.commit()
    partial = False
    unknown = False
    for run_id in run_ids:
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, run_id)
            operation = await session.scalar(select(db.ToolOperation.operation_id).where(
                db.ToolOperation.run_id == run_id,
                db.ToolOperation.status.not_in(("executed", "failed")),
            ).limit(1))
            if operation is not None:
                unknown = True
            elif await session.scalar(select(db.ToolOperation.operation_id).where(
                db.ToolOperation.run_id == run_id,
            ).limit(1)) is not None:
                partial = True
            if run is None:
                child = await session.scalar(select(regression.QualityRegressionChild).where(
                    regression.QualityRegressionChild.regression_id == str(regression_id),
                    regression.QualityRegressionChild.run_id == run_id,
                ))
                # RESERVED is never dispatched. STARTING/RESUMING or a missing receipt
                # cannot prove that a missing execution ledger had no effects.
                if child is None or child.state != "RESERVED":
                    unknown = True
                continue
            if run.state in {"completed", "failed"}:
                partial = True
                continue
            if run.state == "canceled":
                continue
        try:
            access = await messages.run_reader(run_id, request, principal)
            await messages.cancel(run_id, request, access)
        except HTTPException:
            unknown = True
    async with db.SessionLocal() as session:
        # Cancellation can race a dispatch that had already crossed its claim boundary.
        # Re-read operation receipts for all current children before releasing the parent.
        child_runs = select(regression.QualityRegressionChild.run_id).where(
            regression.QualityRegressionChild.regression_id == str(regression_id)
        )
        operations = list((await session.scalars(select(db.ToolOperation.status).where(
            db.ToolOperation.run_id.in_(child_runs)
        ))).all())
        unknown = unknown or any(state not in {"executed", "failed"} for state in operations)
        partial = partial or bool(operations)
        await session.execute(
            update(regression.QualityRegression)
            .where(
                regression.QualityRegression.regression_id == str(regression_id),
                regression.QualityRegression.status == "CANCEL_REQUESTED",
            )
            .values(
                status="CANCEL_REQUESTED" if unknown else "STOPPED_PARTIAL" if partial else "CANCELLED",
                revision=regression.QualityRegression.revision + 1,
            )
        )
        await session.commit()
    return await observed(str(regression_id), principal)


class Continue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    child_run_id: str = Field(pattern=r"^run_[a-f0-9]{20}$")
    expected_last_seq: int = Field(ge=1, le=2000)
    consent: Literal[True]

    @field_validator("consent", mode="before")
    @classmethod
    def explicit_consent(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("explicit consent required")
        return True


@router.post("/{regression_id}/continue", responses={
    403: {"description": "Current owner authorization required"},
    404: {"description": "Bound quality execution unavailable"},
    409: {"description": "Approval, sequence or one-shot execution state differs"},
})
async def continue_regression(regression_id: UUID, body: Continue, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    await quality_replay.continue_child(str(regression_id), body.child_run_id, body.expected_last_seq, principal)
    await execute(str(regression_id), principal)
    return await observed(str(regression_id), principal)
