"""Durable navigation intent, not an evaluation ledger or retry authority."""
import asyncio
import hashlib
import json
import re
from copy import deepcopy
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import update

from . import builder_sessions as sessions
from . import db
from .auth import Role

WALL_SECONDS = 15
SETTLED = {"COMPLETED", "REJECTED_NO_EFFECT", "STOPPED_PARTIAL", "CANCELLED"}

FIELDS = ("last_regression_request_id", "last_regression_request_digest",
          "last_regression_request_body", "last_regression_request_resolved_id")
BODY_KEYS = {"request_id", "dataset_id", "expected_config_digest", "consent", "agent_id", "agent_version"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        allow_nan=False, separators=(",", ":")).encode()).hexdigest()


def valid_body(value):
    if not isinstance(value, dict) or set(value) != BODY_KEYS:
        raise HTTPException(409, "original regression reference invalid")
    for key in ("request_id", "dataset_id"):
        try:
            if str(UUID(value[key])) != value[key]:
                raise ValueError
        except (TypeError, ValueError, AttributeError):
            raise HTTPException(409, "original regression reference invalid") from None
    if (value["consent"] is not True or not isinstance(value["expected_config_digest"], str)
            or re.fullmatch(r"[a-f0-9]{64}", value["expected_config_digest"]) is None
            or not isinstance(value["agent_id"], str) or not 1 <= len(value["agent_id"]) <= 64
            or not isinstance(value["agent_version"], str) or not 1 <= len(value["agent_version"]) <= 32):
        raise HTTPException(409, "original regression reference invalid")
    return deepcopy(value)


async def snapshot(sid, request, op):
    from . import builder_quality as quality
    if op.role < Role.ADMIN:
        raise HTTPException(403, "regression recovery denied")
    token, agent, version = await quality.scope(sid, request, op)
    async with db.SessionLocal() as session:
        row = await sessions.owned_session(session, sid, op)
        if (row.agent_id, row.version) != (agent, version):
            raise HTTPException(409, "regression target changed")
        ref = {field: deepcopy(getattr(row, field)) for field in FIELDS}
    body = ref[FIELDS[2]]
    if ref[FIELDS[0]] is not None:
        body = valid_body(body)
        if (body["request_id"] != ref[FIELDS[0]] or digest(body) != ref[FIELDS[1]]
                or (body["agent_id"], body["agent_version"]) != (agent, version)):
            raise HTTPException(409, "original regression reference changed")
    elif any(value is not None for value in ref.values()):
        raise HTTPException(409, "original regression reference invalid")
    return token, agent, version, ref


def conditions(sid, op, ref, agent, version):
    model = db.BuilderSession
    return (model.id == sid, model.tenant_id == op.tenant, model.user_id == op.user,
            model.agent_id == agent, model.version == version,
            *(getattr(model, key) == value for key, value in ref.items() if key != FIELDS[2]))


async def reserve(sid, body, request, op):
    try:
        await _reserve(sid, body, request, op)
    except TimeoutError:
        raise HTTPException(503, "regression registration timed out; read original request") from None


async def _reserve(sid, body, request, op):
    """Commit before dispatch; replay and unresolved replacement never dispatch."""
    body = valid_body(body)
    async with asyncio.timeout(WALL_SECONDS):
        _, agent, version, before = await snapshot(sid, request, op)
        if (body["agent_id"], body["agent_version"]) != (agent, version):
            raise HTTPException(409, "regression target changed")
        if before[FIELDS[0]] == body["request_id"] or (before[FIELDS[0]] is not None and before[FIELDS[3]] is None):
            raise HTTPException(409, "read original regression request before starting another")
        if before[FIELDS[0]] is not None:
            current = await read(sid, request, op)
            if current["can_start_new"] is not True:
                raise HTTPException(409, "original regression is active or unknown; do not restart")
        # Identity and owned target rechecked after all preparatory awaits.
        if (await snapshot(sid, request, op))[3] != before:
            raise HTTPException(409, "original regression reference changed")
        async with db.SessionLocal() as session:
            result = await session.execute(update(db.BuilderSession).where(*conditions(sid, op, before, agent, version)).values(
                last_regression_request_id=body["request_id"], last_regression_request_digest=digest(body),
                last_regression_request_body=body, last_regression_request_resolved_id=None))
            if result.rowcount != 1:
                raise HTTPException(409, "original regression reference changed")
            await session.commit()


async def resolve(sid, request_id, value, request, op):
    try:
        async with asyncio.timeout(WALL_SECONDS):
            return await _resolve(sid, request_id, value, request, op)
    except TimeoutError:
        raise HTTPException(503, "regression recovery timed out; preserve original request") from None


async def _resolve(sid, request_id, value, request, op):
    """Only a current authorized exact receipt unlocks a later explicit request."""
    from . import builder_quality as quality
    _, agent, version, before = await snapshot(sid, request, op)
    quality.regression_bound(value, agent, version, op)
    try:
        rid = str(UUID(value["regression_id"]))
    except (KeyError, TypeError, ValueError):
        raise HTTPException(502, "regression receipt identifier invalid") from None
    if rid != value["regression_id"]:
        raise HTTPException(502, "regression receipt identifier invalid")
    if before[FIELDS[0]] is None:
        return False  # Legacy requests remain readable, without manufacturing a durable intent.
    if before[FIELDS[0]] != str(request_id):
        return False  # Reading history cannot resolve or overwrite a newer original request.
    body, binding = before[FIELDS[2]], value["binding"]
    if (binding.get("dataset_id") != body["dataset_id"]
            or binding.get("config_digest") != body["expected_config_digest"]):
        raise HTTPException(409, "original regression receipt binding changed")
    if (await snapshot(sid, request, op))[3] != before:
        raise HTTPException(409, "original regression reference changed")
    async with db.SessionLocal() as session:
        result = await session.execute(update(db.BuilderSession).where(*conditions(sid, op, before, agent, version)).values(
            last_regression_request_resolved_id=rid, last_regression_id=rid))
        if result.rowcount != 1:
            raise HTTPException(409, "original regression reference changed")
        await session.commit()
    return True


async def read(sid, request, op):
    from . import builder_quality as quality
    try:
        async with asyncio.timeout(WALL_SECONDS):
            token, agent, version, before = await snapshot(sid, request, op)
            response = {"protocol": "builder-regression-recovery-v1", "session_id": sid,
                "tenant_id": op.tenant, "user_id": op.user, "agent_id": agent, "agent_version": version,
                "request_id": before[FIELDS[0]], "request_digest": before[FIELDS[1]],
                "original_request": before[FIELDS[2]], "status": "no_request", "value": None,
                "no_effect": False, "can_start_new": before[FIELDS[0]] is None,
                "authorizes_publication": False}
            if before[FIELDS[0]] is None:
                return response
            response["status"] = "unknown"
            response["can_start_new"] = False
            try:
                value = await quality.call('/v1/quality/regressions/by-request/' + before[FIELDS[0]], token)
            except HTTPException as exc:
                if exc.status_code not in {404, 502, 503}:
                    raise
                # Even a known prior receipt is not an authorization cache.
                if (await snapshot(sid, request, op))[3] != before:
                    raise HTTPException(409, "original regression reference changed") from None
                return response
            if not await resolve(sid, before[FIELDS[0]], value, request, op):
                raise HTTPException(409, "original regression reference changed")
            response.update(status="verified_current_read", value=value, can_start_new=value.get("status") in SETTLED)
            return response
    except TimeoutError:
        raise HTTPException(503, "regression recovery timed out; preserve original request") from None
