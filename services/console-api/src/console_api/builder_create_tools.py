"""Read-only discovery for the actual owned, unsaved target; never grants bindings."""
from datetime import UTC, datetime

from fastapi import HTTPException, Request
from pydantic import ValidationError

from . import builder_sessions as sessions
from . import capability_catalog as capabilities
from . import db, gateway_client
from .auth import Operator
from .builder_contracts import payload_digest


async def _target(sid: str, op: Operator):
    async with db.SessionLocal() as s:
        row = await sessions.owned_session(s, sid, op)
        target = (row.agent_id, row.version, row.revision)
        if await sessions.target_baseline(s, op, row.agent_id, row.version) is not None:
            raise HTTPException(409, "Target is now saved; refresh its catalog")
        return target


async def catalog(sid: str, request: Request, query: str, limit: int, op: Operator) -> dict:
    """Use only existing target/wildcard discovery bindings and signed-human policy."""
    if (type(query) is not str or not 1 <= len(query) <= 1000 or not query.strip()
            or type(limit) is not int or not 1 <= limit <= 20):
        raise HTTPException(422, "invalid tool query")
    if set(request.query_params) - {"query", "limit"} or any(
        len(request.query_params.getlist(key)) != 1 for key in request.query_params
    ):
        raise HTTPException(400, "catalog scope overrides not accepted")
    token = capabilities._token(request)
    subject = await capabilities._identity(token, op)
    agent, version, revision = await _target(sid, op)
    body = {"query": query, "agent_id": agent, "agent_version": version,
            "agent_tenant": op.tenant, "scope": None, "limit": limit, "taint": []}
    try:
        upstream = await gateway_client.request(
            "POST", "/capabilities/search", user_token=token, json=body, timeout_s=10)
    except gateway_client.GatewayError as exc:
        raise HTTPException(502, "catalog policy source unavailable") from exc
    if upstream.status_code in {401, 403}:
        raise HTTPException(upstream.status_code, "catalog policy source denied the user")
    if upstream.status_code != 200 or len(upstream.content) > capabilities._MAX_RESPONSE_BYTES:
        raise HTTPException(502, "catalog policy source unavailable")
    try:
        result = capabilities.SearchResponse.model_validate(upstream.json())
    except (ValueError, ValidationError) as exc:
        raise HTTPException(502, "catalog policy response invalid") from exc
    if (len(result.items) > limit or any(item.tenant != op.tenant for item in result.items)
            or len({item.id for item in result.items}) != len(result.items)
            or len({item.name for item in result.items}) != len(result.items)):
        raise HTTPException(502, "catalog policy response scope invalid")
    # Re-check the credential and fresh owned target after every upstream await.
    if await capabilities._identity(token, op) != subject:
        raise HTTPException(403, "catalog identity changed")
    if await _target(sid, op) != (agent, version, revision):
        raise HTTPException(409, "Builder target changed; refresh catalog")
    return {"agent_id": agent, "version": version, "tenant_id": op.tenant,
            "subject": subject, "source": "gateway_policy_search", "query": query,
            "tools": [item.model_dump() for item in result.items], "limit": limit,
            "degraded": result.degraded,
            "selection_status": "verified_matches" if result.items else "no_verified_matches",
            "complete": False, "snapshot_guaranteed": False,
            "config_digest": payload_digest(None), "create_context": True, "session_revision": revision,
            "selection_is_authorization": False, "checked_at": datetime.now(UTC).isoformat(),
            "skills": {"status": "not_supported", "items": [],
                       "reason": "Skill resolution requires a saved target version."}}
