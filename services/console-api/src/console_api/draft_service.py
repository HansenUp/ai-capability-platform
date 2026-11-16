"""Shared Console draft application service.

External sessions are flushed, never committed/rolled back: callers can persist
Builder receipts and draft changes atomically in the same database transaction.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ai_contract.execution_constraints import validate_config as validate_execution_constraints
from console_api import lifecycle_batches, rag_mounts, resource_mounts, tenant_governance
from console_api.auth import Operator, Role, assert_assigned
from console_api.db import Agent, AgentVersion, Audit, SessionLocal, UserAgent


def _view(v: AgentVersion) -> dict[str, Any]:
    """版本快照的对外视图。"""
    return {
        "agent_id": v.agent_id,
        "version": v.version,
        "tenant": v.tenant_id,
        "status": v.status,
        "revision": v.revision,
        "system_prompt": v.system_prompt,
        "model_alias": v.model_alias,
        "harness": v.harness,
        "config": v.config,
        "eval_run_ref": v.eval_run_ref,
        "canary": {"percent": v.canary_percent, "allowlist": v.canary_allowlist},
    }


def _config_digest(version: AgentVersion) -> str:
    value = {
        "system_prompt": version.system_prompt,
        "model_alias": version.model_alias,
        "harness": version.harness,
        "config": version.config,
    }
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _audit_summary(version: AgentVersion) -> dict[str, Any]:
    return {
        "status": version.status,
        "model_alias": version.model_alias,
        "harness": version.harness,
        "config_digest": _config_digest(version),
        "canary_percent": version.canary_percent,
    }


class AgentDraft(BaseModel):
    agent_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)
    system_prompt: str = ""
    model_alias: str = Field(default="default-chat", min_length=1, max_length=64)
    harness: str | None = Field(default=None, max_length=32)
    config: dict[str, Any] = Field(default_factory=dict)
    expected_revision: int | None = Field(default=None, strict=True, ge=0)


async def _write_draft(body: AgentDraft, op: Operator, session: AsyncSession) -> AgentVersion:
    if body.agent_id.startswith("platform-builder-") or body.harness == "managed-builder" or "managed_builder" in body.config:
        raise HTTPException(403, "Platform managed Builder definition is protected")
    await lifecycle_batches.assert_mutation_allowed(session, op, body.agent_id, body.version)
    await tenant_governance.enforce_agent_quota(session, op, body.agent_id)
    agent = await session.scalar(select(Agent).where(Agent.tenant_id == op.tenant, Agent.agent_id == body.agent_id))
    if agent is None:
        session.add(Agent(tenant_id=op.tenant, agent_id=body.agent_id, created_by=op.user))
        session.add(UserAgent(tenant_id=op.tenant, user=op.user, agent_id=body.agent_id))
    else:
        await assert_assigned(session, op, body.agent_id)
    v = await session.scalar(select(AgentVersion).where(
        AgentVersion.tenant_id == op.tenant, AgentVersion.agent_id == body.agent_id, AgentVersion.version == body.version,
    ).with_for_update())
    if v is not None and v.status != "draft":
        raise HTTPException(409, "published versions are immutable; create a new version")
    if "expected_revision" in body.model_fields_set:
        if body.expected_revision is None:
            raise HTTPException(422, "expected_revision must be an integer; use 0 to create a new draft")
        if (v is None and body.expected_revision != 0) or (v is not None and body.expected_revision != v.revision):
            raise HTTPException(409, "draft revision conflict; read the current draft before saving again")
    before = _audit_summary(v) if v is not None else None
    v = v or AgentVersion(tenant_id=op.tenant, agent_id=body.agent_id, version=body.version, status="draft")
    v.system_prompt, v.model_alias, v.harness, v.config = body.system_prompt, body.model_alias, body.harness, body.config
    session.add(v)
    session.add(Audit(actor=op.user, tenant_id=op.tenant, action="agent.create", object=f"{body.agent_id}@{body.version}", detail={
        "before": before, "after": _audit_summary(v),
        "_resource": {"protocol": "console-audit-resource-v1", "kind": "agent", "agent_id": body.agent_id},
    }))
    return v


async def save_draft(
    body: AgentDraft, request: Request | None, op: Operator,
    session: AsyncSession | None = None, session_factory: Any = None, before_write: Any = None,
) -> dict[str, Any]:
    """Use existing policy/CAS; external-session result is not a commit receipt.

    Caller-owned sessions must roll back on any exception, including constraints
    or optimistic revision errors. This function never controls their transaction.
    """
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    body = AgentDraft.model_validate(body.model_dump(exclude_unset=True))
    try:
        validate_execution_constraints(body.config)
    except ValueError as exc:
        raise HTTPException(422, f"execution constraints invalid: {exc}") from exc
    if body.config.get("resource_mounts") != [] and "resource_mounts" in body.config:
        if request is None:
            raise HTTPException(403, "resource save requires terminal user authorization")
        await resource_mounts.validate_config(body.config, op, request)
    if "synthetic_rag" in body.config or "synthetic_rag_kb" in body.config:
        # KB 引用的风险/预算判定只认待保存的快照（R-4/QR01），不用请求体自报的其他字段顶替。
        # 只传待保存 config 载荷、**不声明版本绑定**：本函数在校验之后才 _write_draft，首次新建版本
        # 时该版本行尚不存在，声明绑定会被快照解析拒绝（B3 I-01：首存"新建版本+KB 挂载"曾 422）。
        # 版本绑定的解析校验由发布路径承担（那里读的是已存在的版本行）。
        await rag_mounts.validate_config(body.config, op, request, agent={"config": body.config})
    if before_write is not None and session is None:
        raise HTTPException(409, "Managed confirmation requires its original transaction")
    if session is not None:
        if before_write is not None:
            await before_write(session)
        version = await _write_draft(body, op, session)
        await session.flush()
        return _view(version)
    factory = session_factory or SessionLocal
    async with factory() as owned:
        creating_version = await owned.scalar(select(AgentVersion.id).where(
            AgentVersion.tenant_id == op.tenant, AgentVersion.agent_id == body.agent_id, AgentVersion.version == body.version,
        )) is None
        try:
            version = await _write_draft(body, op, owned)
            await owned.commit()
            return _view(version)
        except IntegrityError as exc:
            await owned.rollback()
            if not creating_version:
                raise
            existing = await owned.scalar(select(AgentVersion.id).where(
                AgentVersion.tenant_id == op.tenant, AgentVersion.agent_id == body.agent_id, AgentVersion.version == body.version,
            ))
            if existing is not None:
                raise HTTPException(409, "draft creation conflict; read the current draft before saving again") from exc
            raise
