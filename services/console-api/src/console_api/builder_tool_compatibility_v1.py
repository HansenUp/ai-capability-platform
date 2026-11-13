"""Current saved-target tool observation. No save, Run, invoke, grant or approval."""

from __future__ import annotations

import re
from copy import deepcopy

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select

from . import builder_sessions, db
from . import capability_catalog as capabilities
from .auth import Operator, Role, assert_assigned, require
from .builder_contracts import DraftPayload, payload_digest

PROTOCOL = "builder-tool-compatibility-v1"
PROFILE = "bounded-local-text-v1"
router = APIRouter(prefix="/builder/sessions", route_class=capabilities.CatalogRoute)
_FIELDS = ("system_prompt", "model_alias", "harness", "config")
_KEYS = {
    "protocol",
    "profile",
    "agent_id",
    "version",
    "tenant_id",
    "subject",
    "config_digest",
    "tool_mode",
    "effective_tools",
    "configuration_support",
    "current_authorization",
    "catalog_digest",
    "authorizes_actions",
    "quality_eligible",
    "executes_actions",
    "snapshot_guaranteed",
}


async def _snapshot(agent_id, version, op, session_id=None):
    async with db.SessionLocal() as session:
        await assert_assigned(session, op, agent_id)
        row = await session.scalar(
            select(db.AgentVersion)
            .where(db.AgentVersion.tenant_id == op.tenant, db.AgentVersion.agent_id == agent_id, db.AgentVersion.version == version)
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise HTTPException(404, "saved Agent version unavailable")
        payload = DraftPayload.model_validate({key: getattr(row, key) for key in _FIELDS}).model_dump(mode="json")
        scope = None
        if session_id is not None:
            owned = await builder_sessions.owned_session(session, session_id, op)
            if (owned.agent_id, owned.version) != (agent_id, version):
                raise HTTPException(409, "Builder tool target changed")
            scope = [owned.id, owned.revision, owned.pending_action_id]
        return deepcopy({"revision": row.revision, "status": row.status, "payload": payload, "session": scope})


def _validate_reply(value, agent_id, version, op, subject, payload):
    if (
        type(value) is not dict
        or set(value) != _KEYS
        or value.get("protocol") != PROTOCOL
        or value.get("profile") != PROFILE
        or value.get("agent_id") != agent_id
        or value.get("version") != version
        or value.get("tenant_id") != op.tenant
        or value.get("subject") != subject
        or value.get("config_digest") != payload_digest(payload)
        or any(value.get(key) is not False for key in ("authorizes_actions", "quality_eligible", "executes_actions", "snapshot_guaranteed"))
        or type(value.get("catalog_digest")) is not str
        or re.fullmatch(r"[a-f0-9]{64}", value["catalog_digest"]) is None
    ):
        raise HTTPException(502, "Runtime tool observation binding invalid")
    cfg = payload["config"]
    mode = "inherit" if "tools" not in cfg else "selected" if cfg["tools"] else "none"
    if value.get("tool_mode") != mode or value.get("effective_tools") != cfg.get("tools", ["echo"]):
        raise HTTPException(502, "Runtime tool declaration binding invalid")
    support, authorization = value.get("configuration_support"), value.get("current_authorization")
    if (
        type(support) is not dict
        or set(support) != {"status", "reason_codes"}
        or support.get("status") not in {"supported_configuration", "unsupported", "not_checked"}
        or type(support.get("reason_codes")) is not list
        or any(type(x) is not str for x in support["reason_codes"])
        or type(authorization) is not dict
        or set(authorization) != {"status", "tools"}
        or authorization.get("status") != {"none": "not_applicable", "inherit": "not_checked", "selected": "verified_current_read"}[mode]
        or type(authorization.get("tools")) is not list
    ):
        raise HTTPException(502, "Runtime tool observation semantics invalid")
    expected_support = {"status": "supported_configuration", "reason_codes": []}
    if any(key in cfg for key in ("synthetic_rag", "rag", "retrieval", "retrieval_config", "knowledge")):
        expected_support = {"status": "not_checked", "reason_codes": ["RAG_EXECUTION_PROFILE_NOT_EVALUATED"]}
    elif cfg.get("data_class", "public") != "public":
        expected_support = {"status": "unsupported", "reason_codes": ["LOCAL_TEXT_REQUIRES_PUBLIC_INPUT"]}
    elif mode != "none":
        expected_support = {"status": "unsupported", "reason_codes": ["LOCAL_TEXT_REQUIRES_EXPLICIT_NO_TOOLS"]}
    elif any(
        cfg.get(key)
        for key in ("skills", "hooks", "resource_mounts", "discovery", "summaries", "user_input", "draft_tools", "quality_tools")
    ):
        expected_support = {"status": "unsupported", "reason_codes": ["LOCAL_TEXT_AUXILIARY_CONFIGURATION_UNSUPPORTED"]}
    if support != expected_support:
        raise HTTPException(502, "Runtime local text profile support declaration invalid")
    rows = authorization["tools"]
    if mode != "selected":
        if rows:
            raise HTTPException(502, "Runtime tool observation unexpectedly grants a tool")
    elif len(rows) != len(value["effective_tools"]) or any(
        type(row) is not dict
        or set(row) != {"name", "schema_digest", "decision"}
        or row.get("name") != name
        or row.get("decision") != "allow"
        or type(row.get("schema_digest")) is not str
        or re.fullmatch(r"[a-f0-9]{64}", row["schema_digest"]) is None
        for row, name in zip(rows, value["effective_tools"], strict=True)
    ):
        raise HTTPException(502, "Runtime current tool decisions invalid")


async def inspect_version(
    agent_id: str,
    version: str,
    request: Request,
    op: Operator,
    *,
    expected_catalog_digest: str | None = None,
    session_id: str | None = None,
) -> dict:
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if set(request.query_params) - {"expected_catalog_digest"} or any(
        len(request.query_params.getlist(k)) != 1 for k in request.query_params
    ):
        raise HTTPException(400, "tool compatibility scope overrides are not accepted")
    if expected_catalog_digest is not None and re.fullmatch(r"[a-f0-9]{64}", expected_catalog_digest) is None:
        raise HTTPException(422, "expected catalog digest invalid")
    token = capabilities._token(request)
    subject = await capabilities._identity(token, op)
    before = await _snapshot(agent_id, version, op, session_id)
    body = {"agent_id": agent_id, "version": version, "payload": before["payload"], "profile": PROFILE}
    if expected_catalog_digest is not None:
        body["expected_catalog_digest"] = expected_catalog_digest
    try:
        async with httpx.AsyncClient(timeout=20, transport=capabilities._runtime_transport, follow_redirects=False) as client:
            response = await client.post(
                capabilities._runtime_base() + "/v1/builder/tool-compatibility", headers={"Authorization": "Bearer " + token}, json=body
            )
    except httpx.HTTPError:
        raise HTTPException(502, "Runtime current tool observation unavailable") from None
    if response.status_code in {401, 403, 404, 409, 422}:
        raise HTTPException(response.status_code, "Runtime current tool observation rejected; inspect current target")
    if response.status_code != 200 or len(response.content) > 131072:
        raise HTTPException(502, "Runtime current tool observation unavailable")
    try:
        value = response.json()
    except ValueError:
        raise HTTPException(502, "Runtime current tool observation invalid") from None
    _validate_reply(value, agent_id, version, op, subject, before["payload"])
    if expected_catalog_digest is not None and value["catalog_digest"] != expected_catalog_digest:
        raise HTTPException(409, "current tool schema differs from the expected observation")
    if await capabilities._identity(token, op) != subject or payload_digest(
        await _snapshot(agent_id, version, op, session_id)
    ) != payload_digest(before):
        raise HTTPException(409, "current tool target or identity changed; inspect again")
    return {
        **value,
        "console_binding": {
            "revision": before["revision"],
            "status": before["status"],
            "session_revision": before["session"][1] if before["session"] else None,
        },
    }


async def observe(agent_id, version, request, op, *, session_id=None, expected_catalog_digest=None):
    return await inspect_version(agent_id, version, request, op, session_id=session_id, expected_catalog_digest=expected_catalog_digest)


@router.get("/{session_id}/tool-compatibility")
async def session_observation(
    session_id: str,
    request: Request,
    response: Response,
    expected_catalog_digest: str | None = None,
    op: Operator = Depends(require(Role.ADMIN)),
):
    response.headers["Cache-Control"] = "no-store"
    async with db.SessionLocal() as session:
        row = await builder_sessions.owned_session(session, session_id, op)
        agent_id, version = row.agent_id, row.version
    return await inspect_version(agent_id, version, request, op, session_id=session_id, expected_catalog_digest=expected_catalog_digest)
