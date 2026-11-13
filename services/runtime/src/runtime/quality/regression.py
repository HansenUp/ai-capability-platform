"""One-shot, model-free quality regressions backed by the formal Run ledger.

Only the creating request may dispatch children. Recovery only observes their
reserved IDs; interrupted inline execution is never silently replayed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import JSON, Integer, String, UniqueConstraint, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from runtime.api.auth import Principal
from runtime.config import settings
from runtime.model_versions import _model_path
from runtime.quality import (
    common,
    datasets,
    governed_replay,
    interactive_evidence,
    local_generation,
    source_contracts,
    tool_configuration,
    tool_evidence,
    write_evidence,
)
from runtime.rag import quality as rag_quality
from runtime.run.invariant import message_hash
from runtime.state import db

EVALUATOR_VERSION = datasets.EVALUATOR_VERSION
POLICY = {"version": "quality-model-free-v1", "evaluator_version": EVALUATOR_VERSION, "execution": "one-shot-no-replay"}
TERMINAL = {"COMPLETED", "REJECTED_NO_EFFECT", "STOPPED_PARTIAL", "CANCELLED", "UNKNOWN"}


class QualityRegression(db.Base):
    __tablename__ = "t_quality_regression"
    regression_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(128))
    agent_id: Mapped[str] = mapped_column(String(64))
    agent_version: Mapped[str] = mapped_column(String(32))
    dataset_id: Mapped[str] = mapped_column(String(36))
    request_id: Mapped[str] = mapped_column(String(36))
    request_digest: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24), default="EXECUTING")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    binding: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(db.UTCDateTime, default=lambda: datetime.now(UTC))
    __table_args__ = (UniqueConstraint("tenant_id", "subject", "request_id", name="uq_quality_regression_request"),)


class QualityRegressionChild(db.Base):
    __tablename__ = "t_quality_regression_child"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    regression_id: Mapped[str] = mapped_column(String(36), index=True)
    case_id: Mapped[str] = mapped_column(String(36))
    run_id: Mapped[str] = mapped_column(String(40), unique=True)
    state: Mapped[str] = mapped_column(String(24), default="RESERVED")
    binding_digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(db.UTCDateTime, default=lambda: datetime.now(UTC))
    __table_args__ = (UniqueConstraint("regression_id", "case_id", name="uq_quality_regression_case"),)


def bounded(agent: db.AgentVersion) -> None:
    cfg = agent.config or {}
    local_generation.rules(agent)
    if governed_replay.bounded(agent):
        return
    if "draft_tools" in cfg or "draft_lifecycle" in cfg:
        raise HTTPException(409, "interactive/write quality replay unsupported")
    rag_quality.bounded(agent)
    if _model_path(agent, settings) != "model_free" or cfg.get("data_class", "public") != "public":
        raise HTTPException(409, "quality regression supports model-free public text only")
    tools = tool_evidence.bounded(agent)
    if tools and "synthetic_rag" in cfg:
        raise HTTPException(409, "combined tool and RAG quality is unsupported")
    if any(cfg.get(key) for key in ("skills", "resource_mounts", "knowledge", "retrieval", "hooks", "discovery", "summaries")):
        raise HTTPException(409, "quality regression auxiliary context is unsupported")
    if not tools:
        tool_configuration.require_plain_text(cfg)
    if agent.retrieval_config or cfg.get("user_input"):
        raise HTTPException(409, "quality regression interactive context is unsupported")


async def owned(session: AsyncSession, regression_id: str, principal: Principal) -> QualityRegression:
    common.human(principal)
    row = await session.get(QualityRegression, regression_id, populate_existing=True)
    if row is None or row.tenant_id != principal.tenant_id or row.subject != principal.subject:
        raise HTTPException(404, "quality regression unavailable")
    await common.authorize_agent(session, principal, row.agent_id, row.agent_version)
    return row


def case_binding(row: QualityRegression, case_id: str) -> str:
    return common.digest({"protocol": "quality-child-v1", "regression_id": row.regression_id, "case_id": case_id, "binding": row.binding})


async def evidence(session: AsyncSession, row: QualityRegression, principal: Principal | None = None) -> dict[str, Any]:
    """Recompute every score from immutable dataset and authoritative Run events."""
    reasons: list[str] = []
    if any(
        row.binding.get(key) != value
        for key, value in (
            ("tenant_id", row.tenant_id),
            ("owner", row.subject),
            ("agent_id", row.agent_id),
            ("agent_version", row.agent_version),
            ("dataset_id", row.dataset_id),
        )
    ):
        reasons.append("PARENT_BINDING_INVALID")
    dataset = await session.get(datasets.QualityDataset, row.dataset_id, populate_existing=True)
    cases = dataset.frozen_cases if dataset is not None else None
    if (
        dataset is None
        or dataset.state != "frozen"
        or not cases
        or dataset.tenant_id != row.tenant_id
        or dataset.subject != row.subject
        or dataset.agent_id != row.agent_id
        or dataset.dataset_digest != row.binding.get("dataset_digest")
        or dataset.revision != row.binding.get("dataset_revision")
        or datasets.frozen_digest(dataset, cases) != dataset.dataset_digest
        or row.binding.get("evaluator_version") != EVALUATOR_VERSION
        or row.binding.get("execution_policy_digest") != common.digest(POLICY)
    ):
        reasons.append("DATASET_OR_RULE_BINDING_INVALID")
    agent = await session.scalar(
        select(db.AgentVersion).where(
            db.AgentVersion.tenant_id == row.tenant_id,
            db.AgentVersion.agent_id == row.agent_id,
            db.AgentVersion.version == row.agent_version,
        )
    )
    governed_kind: str | None = None
    if agent is not None and governed_replay.enabled(agent):
        try:
            kinds = governed_replay.types(agent)
            governed_kind = kinds[0] if kinds else None
        except HTTPException:
            reasons.append("GOVERNED_EXECUTION_PROFILE_UNAVAILABLE")
    selected = cases or []
    child_rows = list(
        (await session.scalars(select(QualityRegressionChild).where(QualityRegressionChild.regression_id == row.regression_id))).all()
    )
    by_case = {child.case_id: child for child in child_rows}
    if len(by_case) != len(child_rows) or set(by_case) != {case.get("case_id") for case in selected}:
        reasons.append("CHILD_SELECTION_INCOMPLETE")
    output: list[dict[str, Any]] = []
    verified = passed = 0
    for case in selected:
        child = by_case.get(str(case.get("case_id")))
        why: list[str] = []
        run = await session.get(db.Run, child.run_id, populate_existing=True) if child else None
        events = (
            list(
                (
                    await session.scalars(
                        select(db.RunEventRow).where(db.RunEventRow.run_id == child.run_id).order_by(db.RunEventRow.seq).limit(2001)
                    )
                ).all()
            )
            if child
            else []
        )
        if child is None or child.binding_digest != case_binding(row, str(case.get("case_id"))):
            why.append("CHILD_BINDING_INVALID")
        if run is None or run.state != "completed":
            why.append("RUN_NOT_COMPLETED")
        if run is not None and (
            run.tenant_id != row.tenant_id
            or run.subject != row.subject
            or run.agent_id != row.agent_id
            or run.agent_version != row.agent_version
            or run.session_id != row.regression_id
        ):
            why.append("RUN_SCOPE_INVALID")
        if (
            not events
            or len(events) > 2000
            or (run is not None and len(events) != run.last_seq)
            or any(event.seq != index for index, event in enumerate(events, 1))
        ):
            why.append("EVENT_SEQUENCE_INCOMPLETE")
        if events:
            created = events[0].payload
            source = created.get("quality_source", {})
            if not isinstance(source, dict):
                source = {}
            if (
                events[0].type != "run.created"
                or sum(e.type == "run.created" for e in events) != 1
                or created.get("rollout") != "quality:" + (child.binding_digest if child else "")
                or created.get("initial_messages_hash") != message_hash([{"role": "user", "content": case.get("input")}])
                or source.get("protocol") != common.PROTOCOL
                or source.get("config_digest") != row.binding.get("config_digest")
                or source.get("snapshot_digest") != row.binding.get("snapshot_digest")
                or created.get("agent_id") != row.agent_id
                or created.get("agent_version") != row.agent_version
                or created.get("subject") != row.subject
            ):
                why.append("RUN_PROVENANCE_INVALID")
            governed = agent is not None and governed_replay.enabled(agent)
            tools_profile = agent is not None and tool_evidence.enabled(agent)
            if any(
                (e.type.startswith(("input.", "approval.")) and not governed)
                or (e.type.startswith("tool.") and not tools_profile and not governed)
                or e.type in {"run.error", "context.compacted"}
                or e.payload.get("data_class", "public") != "public"
                or e.payload.get("taint")
                for e in events
            ):
                why.append("UNSUPPORTED_EXECUTION_EVIDENCE")
        answers = [e.payload.get("text") for e in events if e.type == "model.response"]
        stored_input = await session.get(db.RunInput, child.run_id) if child else None
        if (
            stored_input is None
            or stored_input.messages != [{"role": "user", "content": case.get("input")}]
            or (stored_input.fingerprint != message_hash(stored_input.messages))
        ):
            why.append("RUN_INPUT_INVALID")
        governed = agent is not None and governed_replay.enabled(agent)
        tools_profile = agent is not None and tool_evidence.enabled(agent)
        if (
            not answers
            or (len(answers) != 1 and not tools_profile and not governed)
            or len(answers) > 5
            or any(not isinstance(answer, str) for answer in answers)
            or not isinstance(case.get("expected_output"), str)
            or any(e.payload.get("reasoning") or e.payload.get("thinking") for e in events if e.type == "model.response")
        ):
            why.append("EXPECTED_OR_FINAL_TEXT_MISSING")
        final_answer = answers[-1] if answers else None
        rag_evidence: dict[str, Any] | None = None
        quality_evaluation: dict[str, Any] | None = None
        semantic_verified = False
        current_governed: dict[str, Any] = {}
        strict = rag_quality.evaluation_config(agent) is not None if agent is not None else False
        try:
            if agent is None:
                raise HTTPException(409, "quality candidate unavailable")
            rag_evidence = await rag_quality.validate_run(
                session,
                agent,
                principal,
                str(case.get("input", "")),
                events,
                tenant_id=row.tenant_id,
                subject=row.subject,
            )
            kb_case_binding = case.get("kb_evalset")
            if isinstance(kb_case_binding, dict):
                # R-KB EvalSet cases bind the frozen KB index version; the run evidence was already
                # byte-compared against the deterministic recompute in rag_quality._validate_kb_run,
                # so here we pin the case binding to that evidence (index digest + version).
                if (
                    not isinstance(rag_evidence, dict)
                    or kb_case_binding.get("index_digest") != rag_evidence.get("index_digest")
                    or kb_case_binding.get("kb_version") != rag_evidence.get("version")
                ):
                    why.append("RAG_SOURCE_MISMATCH")
            elif rag_quality.stable_evidence(rag_evidence) != rag_quality.stable_evidence(case.get("rag_evidence")):
                why.append("RAG_SOURCE_MISMATCH")
            current_governed = await governed_replay.validate_run(
                session, agent, principal, str(case.get("input", "")), events, row.tenant_id, row.subject
            )
            if "interactive_evidence" in current_governed or "interactive_evidence" in case:
                if interactive_evidence.stable(current_governed.get("interactive_evidence")) != interactive_evidence.stable(
                    case.get("interactive_evidence")
                ):
                    why.append("INTERACTIVE_SOURCE_MISMATCH")
            if "write_evidence" in current_governed or "write_evidence" in case:
                original_write, replayed_write = case.get("write_evidence"), current_governed.get("write_evidence")
                if not isinstance(original_write, dict) or not isinstance(replayed_write, dict):
                    raise HTTPException(409, "write source and replay evidence required")
                write_evidence.distinct_replay(original_write, replayed_write)
            current_local = local_generation.validate_run(agent, str(case.get("input", "")), events)
            if local_generation.stable(current_local) != local_generation.stable(case.get("local_generation_evidence")):
                why.append("LOCAL_GENERATION_SOURCE_MISMATCH")
            await source_contracts.recheck_case(session, agent, principal, case, tenant_id=row.tenant_id, subject=row.subject)
            current_tools = await tool_evidence.validate_run(
                session, agent, principal, events, tenant_id=row.tenant_id, subject=row.subject
            )
            if tool_evidence.stable_evidence(current_tools) != tool_evidence.stable_evidence(case.get("tool_evidence")):
                why.append("TOOL_SOURCE_MISMATCH")
        except HTTPException:
            why.append("SOURCE_EVIDENCE_UNVERIFIABLE")
        generated = isinstance(case.get("rag_evidence"), dict) and rag_quality.is_generated_schema(case["rag_evidence"].get("schema"))
        matches = False
        if not why and not reasons and strict and agent is not None:
            try:
                source_event = next(event for event in events if event.type == "rag.retrieved")
                quality_evaluation = await rag_quality.assess(
                    agent, str(case["input"]), str(final_answer), source_event.payload["citations"], case["expected_output"]
                )
                await rag_quality.recheck(agent, principal, str(case["input"]), tenant_id=row.tenant_id, subject=row.subject)
                semantic_verified = True
                matches = quality_evaluation.get("passed") is True and quality_evaluation.get("status") == "passed"
                if not matches:
                    why.extend(quality_evaluation.get("reason_codes") or ["SEMANTIC_EVALUATION_NOT_PASSED"])
            except HTTPException:
                why.append("SEMANTIC_EVALUATION_UNVERIFIABLE")
        elif not why and not reasons:
            matches = (
                rag_quality.generated_case_passes(str(final_answer), case["expected_output"])
                if generated
                else final_answer == case["expected_output"]
            )
        scored_semantic_failure = strict and semantic_verified and not matches
        verdict = "not_verifiable" if reasons or (why and not scored_semantic_failure) else "passed" if matches else "not_passed"
        if verdict != "not_verifiable":
            verified += 1
        if verdict == "passed":
            passed += 1
        if verdict == "not_passed":
            why.append(
                "FAITHFULNESS_OR_REFERENCE_SEMANTICS_FAILED"
                if strict
                else ("NUMERIC_FACT_OR_CITATION_MISMATCH" if generated else "EXACT_TEXT_MISMATCH")
            )
        output.append(
            {
                "case_id": case.get("case_id"),
                "run_id": child.run_id if child else None,
                "state": run.state if run else (child.state if child else "missing"),
                **(
                    {
                        "execution_kind": governed_kind,
                        "dispatch_state": child.state if child else "missing",
                        "continuation_available": bool(
                            child is not None
                            and child.state == "auth-required"
                            and run is not None
                            and run.state == "working"
                            and row.status == "EXECUTING"
                        ),
                    }
                    if governed_kind is not None
                    else {}
                ),
                "verdict": verdict,
                "reasons": why,
                **({"quality_evaluation": quality_evaluation} if strict else {}),
                **({key: case[key] for key in ("tool_evidence", "attachment_evidence", "local_generation_evidence") if key in case}),
                **current_governed,
            }
        )
    complete = bool(selected) and len(output) == len(selected) and verified == len(selected) and not reasons
    status = row.status
    if status in {"EXECUTING", "UNKNOWN"} and complete:
        status = "COMPLETED"
    return {
        "children": output,
        "summary": {
            "selected_count": len(selected),
            "verified_count": verified,
            "passed_count": passed,
            "pass_rate": passed / len(selected) if complete else None,
        },
        "status": status,
        "reasons": reasons,
        **({"evaluation_scope": governed_replay.SCOPE} if governed_kind is not None else {}),
    }


async def view(session: AsyncSession, row: QualityRegression, principal: Principal | None = None) -> dict[str, Any]:
    observed = await evidence(session, row, principal)
    return {
        "regression_id": row.regression_id,
        "status": observed["status"],
        "revision": row.revision,
        "binding": row.binding,
        "children": observed["children"],
        "summary": observed["summary"],
        "created_at": row.created_at.isoformat(),
        **({"evaluation_scope": observed["evaluation_scope"]} if "evaluation_scope" in observed else {}),
    }
