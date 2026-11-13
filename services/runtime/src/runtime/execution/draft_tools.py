"""Explicit local synthetic write admission; the existing broker remains executor.

This does not approve a call, create an operation, retry a write, or change the
global tool registry. A public synthetic descriptor must be installed explicitly
by the disposable local fixture. Normal policy/approval/idempotency still apply.
"""

from __future__ import annotations

import os
import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select

from ai_contract import RiskLevel, SandboxLevel, ToolSpec
from runtime.api import agent_access, auth, workbench
from runtime.api.auth import Principal
from runtime.assemble.assembler import LOCAL_TOOLS, READ_ARTIFACT_TOOL
from runtime.config import settings
from runtime.model_versions import _model_path
from runtime.quality.common import digest
from runtime.state import db

POLICY = "local-synthetic-write-v1"
TOOL = "ticket.close_batch"
CAPABILITY = "cap.ticket.close_batch"
SCHEMA = "local-synthetic-write-admission-v1"
_INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "ids": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 100,
            "description": '待关闭的工单号列表，如 ["T-1001", "T-1002"]',
        }
    },
    "required": ["ids"],
}
RULES = {
    "policy": POLICY,
    "tool": TOOL,
    "executor": "existing-local-synthetic-broker",
    "business_effect": False,
    "synthetic_effect": "broker-operation-and-result-only",
    "risk": "write_high",
    "approval": "different-current-human-with-bound-params-and-expiry",
    "idempotency": "existing-run-scoped-tool-operation",
    "unknown": "observe-or-explicit-existing-reconciliation-never-automatic-retry",
    "quality": "no-inherited-readonly-quality-eligibility",
}


def enabled(agent: db.AgentVersion) -> bool:
    return "draft_tools" in (agent.config or {})


def bounded(agent: db.AgentVersion) -> bool:
    """Validate an opt-in execution profile, never a substitute for authorization."""
    if not enabled(agent):
        return False
    cfg = agent.config or {}
    if (
        cfg.get("draft_tools") != {"policy": POLICY}
        or cfg.get("tools") != [TOOL]
        or cfg.get("data_class", "public") != "public"
        or _model_path(agent, settings) != "model_free"
        or agent.harness != "mock"
        or agent.retrieval_config
        or any(cfg.get(key) for key in (
            "local_generation", "synthetic_rag", "quality_tools", "skills", "hooks",
            "discovery", "summaries", "user_input", "parallel_tool_calls",
            "resource_mounts", "knowledge", "retrieval", "rag",
        ))
    ):
        raise HTTPException(409, "synthetic write draft configuration unsupported")
    if (
        os.environ.get("RUNTIME_DRAFT_WRITE") != "1"
        or os.environ.get("RUNTIME_DRAFT_REAL") != "1"
        or settings.runtime_env != "dev"
        or not auth.settings.auth_required
        or settings.tool_dispatch != "local"
        or db.engine.url.get_backend_name() != "sqlite"
    ):
        raise HTTPException(503, "synthetic write draft profile unavailable")
    return True


def validate_specs(agent: db.AgentVersion, tools: list[ToolSpec] | None = None) -> dict[str, Any] | None:
    """Check actual assembled metadata so lowered risk can never admit a write."""
    if not bounded(agent):
        return None
    assembled = tools if tools is not None else [LOCAL_TOOLS[TOOL]]
    # The assembler always adds the platform's same-Run artifact reader. It is
    # not a capability grant and its exact descriptor must remain unchanged.
    meta = [spec for spec in assembled if spec.name == READ_ARTIFACT_TOOL.name]
    if len(meta) > 1 or any(spec != READ_ARTIFACT_TOOL for spec in meta):
        raise HTTPException(409, "synthetic write platform descriptor altered")
    selected = [spec for spec in assembled if spec.name != READ_ARTIFACT_TOOL.name]
    if len(selected) != 1:
        raise HTTPException(409, "synthetic write requires one fixed tool")
    spec = selected[0]
    if (
        spec.name != TOOL
        or spec.capability_id != CAPABILITY
        or spec.risk_level != RiskLevel.WRITE_HIGH
        or spec.sandbox_level != SandboxLevel.READ_ONLY
        or spec.data_class != "public"
        or spec.supports_dry_run is not True
        or spec.requires_idempotency_key is not True
        or spec.input_schema != _INPUT_SCHEMA
    ):
        raise HTTPException(409, "synthetic write descriptor unavailable or altered")
    return {"schema": SCHEMA, "policy": POLICY, "rules": RULES, "spec_digest": digest(spec.model_dump(mode="json"))}


def validate_input(value: Any) -> None:
    """Per-call guard for the explicit synthetic fixture namespace."""
    ids = value.get("ids") if isinstance(value, dict) else None
    if (
        not isinstance(value, dict) or set(value) != {"ids"}
        or not isinstance(ids, list) or not 1 <= len(ids) <= 3
        or any(not isinstance(item, str) or not re.fullmatch(r"T-SYNTHETIC-[A-Za-z0-9-]{1,40}", item) for item in ids)
        or len(set(ids)) != len(ids)
    ):
        raise HTTPException(409, "synthetic write requires one to three unique synthetic ticket IDs")


async def validate_current(agent: db.AgentVersion, principal: Principal) -> Principal:
    """Recheck signed caller and ACL at admission/approval; never mint identity."""
    from runtime.rag.execution import current_principal
    from runtime.rag.retrieval import RagError

    bounded(agent)
    workbench.user_scope(principal)
    try:
        current = await current_principal(agent, principal.token, principal.subject)
    except RagError as exc:
        raise HTTPException(401, "synthetic write identity unavailable or expired") from exc
    if not await agent_access.allowed(agent.agent_id, current):
        raise HTTPException(404, "synthetic write Agent unavailable")
    validate_specs(agent)
    return current


async def validate_owner_access(agent: db.AgentVersion, subject: str) -> None:
    """Conservative current owner ACL for a different approver's request.

    No owner JWT or group/role claims are reconstructed from stored history.
    Explicit identity grants or unrestricted ACL suffice; claim-dependent grants
    require the owner to return with a fresh token instead of being inferred.
    """
    bounded(agent)
    if not isinstance(subject, str) or not subject.startswith("human:") or not subject[6:]:
        raise HTTPException(404, "synthetic write owner unavailable")
    if not agent_access.enabled():
        return
    async with db.SessionLocal() as session:
        row = await session.scalar(select(agent_access.AgentAccess).where(
            agent_access.AgentAccess.tenant_id == agent.tenant_id,
            agent_access.AgentAccess.agent_id == agent.agent_id,
        ))
    if row is None or not (row.groups or row.roles or row.allowlist):
        return
    if not {subject, subject[6:]}.intersection(row.allowlist):
        raise HTTPException(404, "synthetic write owner current grant unavailable")
