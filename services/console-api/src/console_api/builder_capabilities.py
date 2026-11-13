"""Session-target read tools over existing current-human authorized catalogs."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from . import builder_create_tools, builder_discovery, builder_sessions as sessions, capability_catalog as capabilities, db, resource_mounts
from .auth import Operator, Role, require

router = APIRouter(prefix="/builder/sessions", route_class=capabilities.CatalogRoute)


async def context(sid: str, request: Request, op: Operator):
    if any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        raise HTTPException(400, "ambiguous catalog query")
    token = capabilities._token(request)
    await capabilities._identity(token, op)
    async with db.SessionLocal() as s:
        row = await sessions.owned_session(s, sid, op)
        baseline = await sessions.target_baseline(s, op, row.agent_id, row.version)
        return row.agent_id, row.version, baseline


def result(sid, op, agent, version, category, catalog, supported=True):
    return {"protocol": "builder-session-capabilities-v1", "session_id": sid,
            "tenant_id": op.tenant, "user_id": op.user, "agent_id": agent, "version": version,
            "category": category, "status": "verified_current_catalog" if supported else "unsupported",
            "catalog": catalog, "selection_is_authorization": False, "complete": False}


@router.get("/{sid}/capabilities/tools")
async def tools(sid: str, request: Request, query: Annotated[str, Query(min_length=1, max_length=1000)],
                limit: Annotated[int, Query(ge=1, le=20)] = 20,
                op: Operator = Depends(require(Role.ADMIN))):
    if not query.strip():
        raise HTTPException(422, "nonblank tool query required")
    if set(request.query_params) - {"query", "limit"}:
        raise HTTPException(400, "catalog scope overrides not accepted")
    agent, version, baseline = await context(sid, request, op)
    if baseline is None:
        catalog = await builder_create_tools.catalog(sid, request, query, limit, op)
        return result(sid, op, agent, version, "tools", catalog)
    catalog = await capabilities.capability_catalog(request, Response(), agent, version, query, limit, op)
    return result(sid, op, agent, version, "tools", catalog)


@router.get("/{sid}/capabilities/skills")
async def skills(sid: str, request: Request, limit: Annotated[int, Query(ge=1, le=20)] = 20,
                 op: Operator = Depends(require(Role.ADMIN))):
    if set(request.query_params) - {"limit"}:
        raise HTTPException(400, "catalog scope overrides not accepted")
    agent, version, baseline = await context(sid, request, op)
    if baseline is None:
        return result(sid, op, agent, version, "skills", {"reason": "Skill dependency policy requires a saved target version.", "items": []}, False)
    catalog = await capabilities.skill_catalog(request, agent, version, limit, op)
    return result(sid, op, agent, version, "skills", catalog)


@router.get("/{sid}/capabilities/resources")
async def resources(sid: str, request: Request, kind: Literal["knowledge", "dataset"] | None = None,
                    limit: Annotated[int, Query(ge=1, le=20)] = 20,
                    op: Operator = Depends(require(Role.ADMIN))):
    agent, version, baseline = await context(sid, request, op)
    if baseline is None:
        catalog = await builder_discovery.create_context(request, kind, limit, op)
    else:
        catalog = await resource_mounts.catalog(request, agent, version, kind, limit, op)
    return result(sid, op, agent, version, "resources", catalog)
