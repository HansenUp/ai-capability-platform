"""Current verified human candidate for an explicit evaluation allowlist choice.

Read-only. Selecting this subject grants no permission and never edits or applies
an allowlist. Publishing still uses the existing user confirmation and gates.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from . import capability_catalog as catalog
from .auth import Operator, Role, require

PROTOCOL = "builder-evaluation-principal-v1"
router = APIRouter(prefix="/builder", route_class=catalog.CatalogRoute)


@router.get("/evaluation-principal")
async def principal(
    request: Request,
    response: Response,
    agent_id: str = Query(min_length=1, max_length=64),
    version: str = Query(min_length=1, max_length=32),
    op: Operator = Depends(require(Role.ADMIN)),
):
    response.headers["Cache-Control"] = "no-store"
    if set(request.query_params) != {"agent_id", "version"} or any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        raise HTTPException(400, "Evaluation principal scope overrides are not accepted")
    if agent_id.startswith("platform-builder-"):
        raise HTTPException(403, "Protected Builder is not an evaluation target")
    token = catalog._token(request)
    subject = await catalog._identity(token, op)
    _, before = await catalog._snapshot(op, agent_id, version)
    current_subject = await catalog._identity(token, op)
    _, after = await catalog._snapshot(op, agent_id, version)
    if current_subject != subject or before != after:
        raise HTTPException(409, "Evaluation target changed; reload the current verified subject")
    return {
        "protocol": PROTOCOL,
        "agent_id": agent_id,
        "version": version,
        "tenant_id": op.tenant,
        "user_id": op.user,
        "subject": subject,
        "verified": True,
        "source": "runtime-workbench-identity",
        "selection_is_authorization": False,
    }
