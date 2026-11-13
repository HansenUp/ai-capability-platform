"""Shared quality provenance and current human authorization.

Rollout and evaluation bookkeeping are excluded from execution digests so a
pre-release can be evaluated before promotion without invalidating its content.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from runtime.api.auth import Principal
from runtime.state.db import AgentVersion, DebugAttempt, Run

PROTOCOL = "quality-source-v1"


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def config_digest(agent: AgentVersion) -> str:
    return digest({name: getattr(agent, name) for name in ("system_prompt", "model_alias", "harness", "config")})


def snapshot_digest(agent: AgentVersion) -> str:
    fields = (
        "tenant_id",
        "agent_id",
        "version",
        "model_alias",
        "harness",
        "system_prompt",
        "config",
        "harness_version",
        "model_resolved",
        "skills_digest",
        "skills_lock",
        "tools_schema_version",
        "retrieval_config",
    )
    return digest({name: getattr(agent, name) for name in fields})


def source_binding(agent: AgentVersion) -> dict[str, Any]:
    return {
        "protocol": PROTOCOL,
        "config_digest": config_digest(agent),
        "snapshot_digest": snapshot_digest(agent),
        "agent_revision": agent.revision,
    }


def human(principal: Principal) -> str:
    from runtime.api.workbench import user_scope

    return user_scope(principal)


async def authorize_agent(session: AsyncSession, principal: Principal, agent_id: str, version: str | None = None) -> AgentVersion:
    from runtime.api import agent_access

    human(principal)
    if not await agent_access.allowed(agent_id, principal):
        raise HTTPException(404, "quality Agent unavailable")
    query = select(AgentVersion).where(AgentVersion.tenant_id == principal.tenant_id, AgentVersion.agent_id == agent_id)
    if version is not None:
        query = query.where(AgentVersion.version == version)
    agent = await session.scalar(query.order_by(AgentVersion.id.desc()).limit(1))
    if agent is None:
        # An executed Console-signed private draft can supply captures before a
        # formal candidate exists. Never create or publish an AgentVersion here.
        from runtime import draft_execution

        drafts = select(DebugAttempt).where(
            DebugAttempt.tenant_id == principal.tenant_id,
            DebugAttempt.subject == principal.subject,
            DebugAttempt.source_agent == agent_id,
        )
        if version is not None:
            drafts = drafts.where(DebugAttempt.source_version == version)
        rows = (await session.scalars(drafts.order_by(DebugAttempt.created_at.desc()).limit(100))).all()
        for row in rows:
            run_id = (row.result or {}).get("run_id")
            if (row.result or {}).get("execution_mode") != "local_real" or not isinstance(run_id, str):
                continue
            run = await session.get(Run, run_id, populate_existing=True)
            if run is not None:
                isolated = await draft_execution.load_for_run(run, principal)
                if isolated is not None:
                    return isolated
        raise HTTPException(404, "quality Agent unavailable")
    return agent


async def authorize_run_agent(session: AsyncSession, principal: Principal, run: Run) -> AgentVersion:
    """An isolated Run always uses its exact private snapshot, even after publish."""
    human(principal)
    from runtime import draft_execution

    isolated = await draft_execution.load_for_run(run, principal)
    if isolated is not None:
        return isolated
    return await authorize_agent(session, principal, run.agent_id, run.agent_version)


async def authorize_snapshot(session: AsyncSession, principal: Principal, expected: AgentVersion) -> AgentVersion:
    """A private source remains private after a same-named formal version appears."""
    latest = await authorize_agent(session, principal, expected.agent_id, expected.version)
    if snapshot_digest(latest) == snapshot_digest(expected):
        return latest
    if expected.status == "draft":
        from runtime import draft_execution

        rows = (await session.scalars(select(DebugAttempt).where(
            DebugAttempt.tenant_id == principal.tenant_id,
            DebugAttempt.subject == principal.subject,
            DebugAttempt.source_agent == expected.agent_id,
            DebugAttempt.source_version == expected.version,
        ).order_by(DebugAttempt.created_at.desc()).limit(100))).all()
        for row in rows:
            run_id = (row.result or {}).get("run_id")
            if not isinstance(run_id, str):
                continue
            run = await session.get(Run, run_id, populate_existing=True)
            if run is not None:
                isolated = await draft_execution.load_for_run(run, principal)
                if isolated is not None and snapshot_digest(isolated) == snapshot_digest(expected):
                    return isolated
    raise HTTPException(409, "quality candidate snapshot changed")
