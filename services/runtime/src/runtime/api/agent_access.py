"""Agent入口可见范围：仅约束新请求，既有Run读取/续跑保留其原授权。"""

from __future__ import annotations

import os
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column

from runtime.api.auth import Principal, require_admin
from runtime.state.db import Base, SessionLocal

router = APIRouter()


class AgentAccess(Base):
    __tablename__ = "t_agent_access"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    agent_id: Mapped[str] = mapped_column(String(64))
    groups: Mapped[list[str]] = mapped_column(JSON, default=list)
    roles: Mapped[list[str]] = mapped_column(JSON, default=list)
    allowlist: Mapped[list[str]] = mapped_column(JSON, default=list)
    __table_args__ = (UniqueConstraint("tenant_id", "agent_id", name="uq_agent_access"),)


def enabled() -> bool:
    return os.environ.get("RUNTIME_AGENT_ACCESS") == "1"


class VisibilityBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    groups: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(default_factory=list, max_length=1000)
    roles: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(default_factory=list, max_length=1000)
    allowlist: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(default_factory=list, max_length=1000)


@router.put("/admin/agents/{agent_id}/visibility")
async def set_access(
    agent_id: str, body: VisibilityBody, tenant_id: str = Query(min_length=1, max_length=64), principal: Principal = Depends(require_admin)
) -> dict[str, Any]:
    if not enabled():
        raise HTTPException(503, "Agent access synchronization is disabled")
    if principal.tenant_id != tenant_id:
        raise HTTPException(404, "Agent unavailable")
    async with SessionLocal() as session:
        row = await session.scalar(
            select(AgentAccess).where(AgentAccess.tenant_id == tenant_id, AgentAccess.agent_id == agent_id).with_for_update()
        )
        row = row or AgentAccess(tenant_id=tenant_id, agent_id=agent_id)
        row.groups, row.roles, row.allowlist = sorted(set(body.groups)), sorted(set(body.roles)), sorted(set(body.allowlist))
        session.add(row)
        await session.commit()
    return {
        "agent_id": agent_id,
        "tenant_id": tenant_id,
        "groups": row.groups,
        "roles": row.roles,
        "allowlist": row.allowlist,
        "scope": "new_requests_only",
    }


async def allowed(agent_id: str, principal: Principal) -> bool:
    if not enabled():
        return True
    async with SessionLocal() as session:
        row = await session.scalar(
            select(AgentAccess).where(AgentAccess.tenant_id == principal.tenant_id, AgentAccess.agent_id == agent_id)
        )
        if row is None or not (row.groups or row.roles or row.allowlist):
            return True
        identities = {principal.subject}
        if principal.subject.startswith("human:"):
            identities.add(principal.subject[6:])
        return bool(
            identities.intersection(row.allowlist) or principal.roles.intersection(row.roles) or principal.groups.intersection(row.groups)
        )
