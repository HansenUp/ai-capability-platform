"""One-shot local draft Runs without publishing or persisting AgentVersion rows.

The Console-signed DebugAttempt remains the immutable authority. A real Run uses
the normal driver/gates/budgets/event log, with an explicit isolated rollout tag.
An uncertain attempt is observed, never dispatched a second time.
"""

from __future__ import annotations

import os
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any, cast

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_contract import Event, TextEvent, UsageEvent
from runtime import credentials
from runtime.api import auth, workbench
from runtime.api.auth import Principal
from runtime.config import settings
from runtime.loop import runner
from runtime.model_versions import _model_path
from runtime.quality import common
from runtime.run import invariant
from runtime.state import db

MODE = "local_real"
PROTOCOL = "isolated-draft-run-v1"
ROLLOUT_PREFIX = "isolated-draft:"
READ_TOOLS = frozenset({"echo", "ticket.search", "ticket.get"})


PUBLIC_GENERATION_ERRORS = frozenset({
    "RAG_GENERATION_CITATION_INVALID", "RAG_GENERATION_OUTPUT_INVALID",
    "RAG_GENERATION_INCOMPLETE", "RAG_GENERATION_INPUT_INVALID", "RAG_GENERATION_FAILED",
})


def safe_run_error_code(payload: Any) -> str | None:
    code = payload.get("code") if type(payload) is dict else None
    return code if type(code) is str and code in PUBLIC_GENERATION_ERRORS else None


async def _current_identity(agent: db.AgentVersion, principal: Principal) -> Principal:
    from runtime.api import agent_access
    from runtime.rag import execution
    from runtime.rag.retrieval import RagError

    try:
        current = await execution.current_principal(agent, principal.token, principal.subject)
    except RagError as exc:
        raise HTTPException(401, "signed draft identity unavailable or expired") from exc
    if not await agent_access.allowed(agent.agent_id, current):
        raise HTTPException(404, "isolated draft unavailable")
    return current


def agent_from_attempt(row: db.DebugAttempt) -> db.AgentVersion:
    """Materialize a detached execution snapshot, never add it to a session."""
    from runtime.api.draft_debug import Snapshot, snapshot_digest

    try:
        snapshot = Snapshot.model_validate(row.snapshot)
        if (
            snapshot_digest(snapshot) != row.snapshot_digest
            or snapshot.agent_id != row.source_agent
            or snapshot.version != row.source_version
        ):
            raise ValueError("snapshot mismatch")
    except (ValueError, TypeError) as exc:
        raise HTTPException(409, "isolated draft snapshot integrity differs") from exc
    return db.AgentVersion(
        tenant_id=row.tenant_id,
        agent_id=snapshot.agent_id,
        version=snapshot.version,
        revision=1,
        status="draft",
        model_alias=snapshot.model_alias,
        harness=snapshot.harness,
        system_prompt=snapshot.system_prompt,
        config=snapshot.config,
        harness_version=None,
        model_resolved=None,
        skills_digest=None,
        skills_lock=None,
        tools_schema_version=None,
        retrieval_config=None,
        eval_run_ref=None,
        eval_passed=None,
        rollout_percent=0,
        rollout_allowlist=[],
    )


async def validate_local(agent: db.AgentVersion, principal: Principal) -> None:
    """Bound the new path to actual local runner execution and read-only tools."""
    workbench.user_scope(principal)
    if (
        os.environ.get("RUNTIME_DRAFT_REAL") != "1"
        or auth.settings.runtime_env != "dev"
        or not auth.settings.auth_required
        or db.engine.url.get_backend_name() != "sqlite"
    ):
        raise HTTPException(503, "local real draft profile is disabled")
    if agent.tenant_id != principal.tenant_id:
        raise HTTPException(404, "isolated draft unavailable")
    from runtime.execution import draft_lifecycle, draft_tools, governed_profile, local_generation

    governed_profile.kind_of(agent)
    cfg = agent.config or {}
    interactive = draft_lifecycle.validate_interactive(agent)
    writing = draft_tools.bounded(agent)
    if writing:
        draft_tools.validate_specs(agent)
    try:
        local_generation.validate(agent)
    except local_generation.LocalGenerationError as exc:
        raise HTTPException(409, str(exc)) from exc
    names = cfg.get("tools", ["echo"])
    if _model_path(agent, settings) != "model_free":
        raise HTTPException(409, "local draft supports local adapters and explicit local RAG only")
    if not writing and (not isinstance(names, list) or any(not isinstance(name, str) or name not in READ_TOOLS for name in names)):
        raise HTTPException(409, "local draft permits read-only synthetic tools only")
    if any(cfg.get(key) for key in ("skills", "hooks", "discovery", "summaries")):
        raise HTTPException(409, "local draft auxiliary or interactive execution is unsupported")
    if cfg.get("user_input") and not interactive:
        raise HTTPException(409, "interactive draft requires an explicit governed lifecycle policy")
    if cfg.get("data_class", "public") != "public":
        raise HTTPException(409, "local draft requires explicitly synthetic public input")
    # Same signed identity, source/model availability and execution contracts as
    # a formal Run. No provider, alternate model or permissive RAG fallback.
    from runtime import output_schema, resource_context
    from runtime.context import metering
    from runtime.harness import registry
    from runtime.rag import execution

    current = await _current_identity(agent, principal)
    output_schema.validate_harness(output_schema.config_of(cfg), registry.get(agent.harness))
    metering.config_of(cfg)
    await resource_context.resolve_for_execution(agent, current.token, current.subject)
    await execution.validate(agent, current.token, current.subject)
    # Fresh selected-tool execution admission (explicit dev profile): the last
    # gate before any Run is dispatched. Rejected admission never creates a Run
    # or tool event; the reason code stays in the HTTP rejection.
    from runtime.execution import selected_admission_v1

    if selected_admission_v1.enforcement_enabled() and selected_admission_v1.required(agent):
        await selected_admission_v1.admit_agent(agent, principal, purpose="draft_run")


async def _owned(session: AsyncSession, attempt_id: str, principal: Principal) -> db.DebugAttempt:
    row = await session.get(db.DebugAttempt, attempt_id, populate_existing=True)
    if (
        row is None
        or row.tenant_id != principal.tenant_id
        or row.subject != principal.subject
        or row.scope_id != workbench.user_scope(principal)
    ):
        raise HTTPException(404, "isolated draft attempt unavailable")
    return row


async def execute(row: db.DebugAttempt, principal: Principal) -> dict[str, Any]:
    """Parent already committed PREPARED→EXECUTING; reserve and drive once.

    Run creation and the attempt's run_id binding commit together. If the process
    stops afterwards, a later call cannot generate another Run or execute it.
    """
    from runtime.api.draft_debug import event

    started = time.monotonic()
    async with db.SessionLocal() as session:
        scope = await workbench.lock_scope(session, workbench.user_scope(principal))
        current = await _owned(session, row.attempt_id, principal)
        if (
            current.status != "EXECUTING"
            or current.acknowledged
            or current.fingerprint != row.fingerprint
            or current.revision != row.revision
            or scope.active_attempt != current.attempt_id
            or (current.result or {}).get("execution_mode") != MODE
            or (current.result or {}).get("run_id") is not None
        ):
            raise HTTPException(409, "isolated draft already started or execution binding changed")
        agent = agent_from_attempt(current)
        await validate_local(agent, principal)
        from runtime.execution.governed_profile import clean_input

        clean_input(agent, current.input_text)
        messages = [{"role": "user", "content": current.input_text}]
        run_id = await runner.persist_run(
            session,
            agent,
            principal.subject,
            None,
            actor=principal.actor,
            rollout=ROLLOUT_PREFIX + current.attempt_id,
            initial_messages=messages,
            durable=False,
        )
        session.add(db.RunInput(run_id=run_id, messages=messages, fingerprint=invariant.message_hash(messages)))
        binding = {
            "protocol": PROTOCOL,
            "execution_mode": MODE,
            "formal_run": False,
            "external_effect": False,
            "run_id": run_id,
            "snapshot_digest": current.snapshot_digest,
            "quality_capture_supported": (
                not any(key in (agent.config or {}) for key in ("draft_lifecycle", "draft_tools"))
                or "quality_governed" in (agent.config or {})
            ),
        }
        current.result = binding
        await session.commit()
    await event(row.debug_id, "debug.started", binding)
    text = ""
    usage: dict[str, Any] | None = None
    stream = cast(
        AsyncGenerator[Event, None],
        runner.drive(
            run_id,
            agent,
            principal.subject,
            messages,
            credential=principal.token,
            credential_subject=principal.subject,
            credential_expires_at=credentials.token_expiry(principal.token) if principal.token else None,
        ),
    )
    async with aclosing(stream):
        async for item in stream:
            if isinstance(item, TextEvent):
                text = (text + item.delta)[:16384]
                await event(row.debug_id, "text.delta", {"delta": item.delta})
            elif isinstance(item, UsageEvent):
                usage = item.model_dump(mode="json")
                await event(row.debug_id, "model.usage", usage)
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, run_id, populate_existing=True)
        if run is None:
            raise HTTPException(409, "isolated draft Run unavailable")
        state = run.state
        # Project only a fixed public code from this original persisted Run.
        # Provider messages, raw output and prompts never enter the debug receipt.
        run_error_code = None
        if state == "failed":
            failure = await session.scalar(select(db.RunEventRow).where(
                db.RunEventRow.run_id == run_id, db.RunEventRow.type == "run.error"
            ).order_by(db.RunEventRow.seq.desc()).limit(1))
            if failure is not None:
                run_error_code = safe_run_error_code(failure.payload)
    result = binding | {
        "text": text,
        "usage": usage,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
        "cost": None,
        "cost_reason": "local-isolated execution; provider billing unavailable",
        "external_effect": False,
        "run_state": state,
    }
    if run_error_code is not None:
        result["run_error_code"] = run_error_code
    await event(
        row.debug_id, "debug.completed" if state in {"completed", "failed", "canceled"} else "debug.suspended",
        {"run_id": run_id, "run_state": state},
    )
    return result


async def load_for_run(run: db.Run, principal: Principal, *, approval: bool = False) -> db.AgentVersion | None:
    """Resolve only an exactly bound isolated Run; never fall back on corruption."""
    async with db.SessionLocal() as session:
        created = await session.get(db.RunEventRow, {"run_id": run.run_id, "seq": 1})
        rollout = created.payload.get("rollout") if created else None
        if not isinstance(rollout, str) or not rollout.startswith(ROLLOUT_PREFIX):
            # A tampered discriminator must not make an already bound draft Run
            # resolve as a same-named published AgentVersion.
            linked = await session.scalar(
                select(db.DebugAttempt.attempt_id).where(db.DebugAttempt.result["run_id"].as_string() == run.run_id)
            )
            if linked is not None:
                raise HTTPException(409, "isolated draft Run discriminator differs")
            return None
        if approval and principal.subject != run.subject:
            row = await session.get(db.DebugAttempt, rollout.removeprefix(ROLLOUT_PREFIX), populate_existing=True)
            if row is None or row.tenant_id != principal.tenant_id or row.subject != run.subject:
                raise HTTPException(404, "isolated draft approval unavailable")
        else:
            row = await _owned(session, rollout.removeprefix(ROLLOUT_PREFIX), principal)
        agent = agent_from_attempt(row)
        binding = row.result or {}
        if (
            created is None
            or created.type != "run.created"
            or run.tenant_id != row.tenant_id
            or run.subject != row.subject
            or run.agent_id != agent.agent_id
            or run.agent_version != agent.version
            or binding.get("protocol") != PROTOCOL
            or binding.get("execution_mode") != MODE
            or binding.get("run_id") != run.run_id
            or binding.get("snapshot_digest") != row.snapshot_digest
            or created.payload.get("subject") != row.subject
            or created.payload.get("agent_id") != agent.agent_id
            or created.payload.get("agent_version") != agent.version
            or created.payload.get("quality_source") != common.source_binding(agent)
        ):
            raise HTTPException(409, "isolated draft Run snapshot binding differs")
        if approval and principal.subject != run.subject:
            from runtime.api.auth import approver_denial
            from runtime.execution import draft_tools

            if approver_denial(principal, run.subject) is not None or not draft_tools.enabled(agent):
                raise HTTPException(404, "isolated draft approval unavailable")
            await draft_tools.validate_current(agent, principal)
            await draft_tools.validate_owner_access(agent, run.subject)
            return agent
        current = await _current_identity(agent, principal)
        from runtime.rag import execution

        await execution.validate(agent, current.token, current.subject)
        return agent
