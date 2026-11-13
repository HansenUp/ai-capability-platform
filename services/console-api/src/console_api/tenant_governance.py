"""持久化Console租户配额与治理成员映射，不冒充IdP账号/角色授权。"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import JSON, Integer, String, Text, UniqueConstraint, func, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column
from starlette.responses import JSONResponse

from console_api.auth import Operator, Role, require
from console_api.db import Agent, Audit, Base, DirectoryUser, SessionLocal

DEFAULT_MAX_AGENTS = None


class TenantGovernance(Base):
    __tablename__ = "t_console_tenant_governance"
    __table_args__ = {"mysql_collate": "utf8mb4_bin"}
    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(128), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    max_agents: Mapped[int | None] = mapped_column(Integer, nullable=True)


class GovernanceGroup(Base):
    __tablename__ = "t_console_governance_group"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    key: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    member_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_console_governance_group"), {"mysql_collate": "utf8mb4_bin"})


class GovernanceRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                response = await original(request)
            except HTTPException as error:
                response = JSONResponse({"detail": error.detail}, status_code=error.status_code, headers=error.headers)
            except RequestValidationError:
                response = JSONResponse({"detail": "invalid tenant governance request"}, status_code=422)
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = "X-Console-Tenant, X-Console-User, X-Console-Role"
            return response

        return handle


router = APIRouter(prefix="/tenant-governance", route_class=GovernanceRoute, tags=["Console tenant governance"])


class TenantBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    display_name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=500)
    max_agents: int | None = Field(default=None, ge=0, le=100000)

    @field_validator("display_name", "description")
    @classmethod
    def readable(cls, value: str) -> str:
        if value != value.strip() or any(unicodedata.category(c).startswith("C") for c in value):
            raise ValueError("invalid display metadata")
        return value


class GroupBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    display_name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=500)
    member_ids: list[Annotated[int, Field(gt=0, le=2**31 - 1)]] = Field(default_factory=list, max_length=1000)

    @field_validator("display_name", "description")
    @classmethod
    def readable(cls, value: str) -> str:
        if value != value.strip() or any(unicodedata.category(c).startswith("C") for c in value):
            raise ValueError("invalid display metadata")
        return value

    @field_validator("member_ids")
    @classmethod
    def unique_members(cls, value: list[int]) -> list[int]:
        if len(value) != len(set(value)):
            raise ValueError("duplicate members")
        return value


def tenant_values(tenant: str) -> dict[str, Any]:
    return {"tenant_id": tenant, "display_name": tenant, "description": "", "max_agents": DEFAULT_MAX_AGENTS}


async def _locked_tenant(session: AsyncSession, tenant: str) -> TenantGovernance:
    values = tenant_values(tenant)
    statement: Any
    if session.get_bind().dialect.name == "mysql":
        statement = mysql_insert(TenantGovernance).values(**values).on_duplicate_key_update(tenant_id=tenant)
    else:
        statement = sqlite_insert(TenantGovernance).values(**values).on_conflict_do_nothing(index_elements=["tenant_id"])
    await session.execute(statement)
    row = await session.scalar(select(TenantGovernance).where(TenantGovernance.tenant_id == tenant).with_for_update())
    if row is None:
        raise HTTPException(503, "tenant quota unavailable")
    return row


async def enforce_agent_quota(session: AsyncSession, op: Operator, agent_id: str) -> None:
    """在创建Agent的同事务先锁租户；更新既有Agent版本不新增配额消耗。"""
    row = await _locked_tenant(session, op.tenant)
    exists = await session.scalar(select(Agent.id).where(Agent.tenant_id == op.tenant, Agent.agent_id == agent_id))
    if exists is not None:
        return
    count = await session.scalar(select(func.count()).select_from(Agent).where(Agent.tenant_id == op.tenant))
    if row.max_agents is not None and int(count or 0) >= row.max_agents:
        raise HTTPException(409, "tenant Agent quota reached")


async def tenant_view(session: AsyncSession, op: Operator) -> dict[str, Any]:
    row = await session.get(TenantGovernance, op.tenant)
    values = (
        tenant_values(op.tenant)
        if row is None
        else {"tenant_id": row.tenant_id, "display_name": row.display_name, "description": row.description, "max_agents": row.max_agents}
    )
    count = await session.scalar(select(func.count()).select_from(Agent).where(Agent.tenant_id == op.tenant))
    return values | {
        "current_agents": int(count or 0),
        "quota_enforced_scope": "new_console_agents",
        "group_scope": "local_governance_mapping_not_idp",
        "role_binding_scope": "existing_agent_admin_assignments",
        "console_role": op.role.name,
    }


@router.get("")
async def get_tenant(op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    async with SessionLocal() as session:
        return await tenant_view(session, op)


@router.put("")
async def put_tenant(body: TenantBody, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    async with SessionLocal() as session:
        row = await _locked_tenant(session, op.tenant)
        before = {"display_name": row.display_name, "description": row.description, "max_agents": row.max_agents}
        for key, value in body.model_dump().items():
            setattr(row, key, value)
        session.add(
            Audit(
                actor=op.user,
                tenant_id=op.tenant,
                action="tenant.governance.update",
                object=op.tenant,
                detail={"before": before, "after": body.model_dump(), "quota_scope": "new_console_agents"},
            )
        )
        await session.commit()
        return await tenant_view(session, op)


def group_view(row: GovernanceGroup) -> dict[str, Any]:
    return {
        "key": row.key,
        "display_name": row.display_name,
        "description": row.description,
        "member_ids": row.member_ids,
        "scope": "local_governance_mapping_not_idp",
    }


@router.get("/groups")
async def groups(op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    async with SessionLocal() as session:
        rows = (
            await session.scalars(
                select(GovernanceGroup).where(GovernanceGroup.tenant_id == op.tenant).order_by(GovernanceGroup.key).limit(1001)
            )
        ).all()
        if len(rows) > 1000:
            raise HTTPException(409, "group directory exceeds bounded display")
        return {"items": [group_view(row) for row in rows], "scope": "local_governance_mapping_not_idp"}


@router.put("/groups/{key}")
async def save_group(
    body: GroupBody, key: str = Path(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$"), op: Operator = Depends(require(Role.TENANT_ADMIN))
) -> dict[str, Any]:
    async with SessionLocal() as session:
        await _locked_tenant(session, op.tenant)
        if body.member_ids:
            found = set(
                (
                    await session.scalars(
                        select(DirectoryUser.id).where(DirectoryUser.tenant_id == op.tenant, DirectoryUser.id.in_(body.member_ids))
                    )
                ).all()
            )
            if found != set(body.member_ids):
                raise HTTPException(422, "members unavailable in current tenant directory")
        row = await session.scalar(
            select(GovernanceGroup).where(GovernanceGroup.tenant_id == op.tenant, GovernanceGroup.key == key).with_for_update()
        )
        before = group_view(row) if row is not None else None
        row = row or GovernanceGroup(tenant_id=op.tenant, key=key)
        row.display_name, row.description, row.member_ids = body.display_name, body.description, list(body.member_ids)
        session.add(row)
        session.add(
            Audit(
                actor=op.user,
                tenant_id=op.tenant,
                action="tenant.group.update",
                object=key,
                detail={"before": before, "after": body.model_dump(), "idp_authorization_changed": False},
            )
        )
        await session.commit()
        return group_view(row)


@router.delete("/groups/{key}")
async def remove_group(key: str, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    async with SessionLocal() as session:
        row = await session.scalar(
            select(GovernanceGroup).where(GovernanceGroup.tenant_id == op.tenant, GovernanceGroup.key == key).with_for_update()
        )
        if row is None:
            raise HTTPException(404, "group unavailable")
        session.add(
            Audit(
                actor=op.user,
                tenant_id=op.tenant,
                action="tenant.group.delete",
                object=key,
                detail={"before": group_view(row), "after": None, "idp_authorization_changed": False},
            )
        )
        await session.delete(row)
        await session.commit()
        return {"deleted": key, "idp_authorization_changed": False}
