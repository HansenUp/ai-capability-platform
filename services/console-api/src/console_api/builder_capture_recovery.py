"""Durable capture intent: identifiers/metadata only, never a retry authority.

Runtime opt-in request proof is checked against the exact original Confirm;
404/timeout is unknown, not no-effect. No native generation is started here.
"""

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
READ_WALL_SECONDS = 120
IDENTITY_WALL_SECONDS = 5
FIELDS = ("last_capture_intent_request_id", "last_capture_intent_digest", "last_capture_intent_body", "last_capture_intent_resolved_id")
WIRE_KEYS = {"request_id", "run_id", "fields", "expected_last_seq", "preview_digest", "consent"}
BODY_KEYS = WIRE_KEYS | {"agent_id", "agent_version"}
PROOF_KEYS = {
    "protocol",
    "request_id",
    "request_digest",
    "tenant_id",
    "subject",
    "agent_id",
    "agent_version",
    "source_run_id",
    "source_last_seq",
    "fields",
}
SHA = re.compile(r"[a-f0-9]{64}\Z")


def reject(message="original capture reference invalid", status=409):
    raise HTTPException(status, message)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def canonical_uuid(value):
    try:
        return type(value) is str and str(UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def valid_body(value):
    if type(value) is not dict or set(value) != BODY_KEYS or not canonical_uuid(value["request_id"]):
        reject()
    if (
        value["consent"] is not True
        or type(value["run_id"]) is not str
        or re.fullmatch(r"[A-Za-z0-9_-]{1,40}", value["run_id"]) is None
        or type(value["expected_last_seq"]) is not int
        or not 1 <= value["expected_last_seq"] <= 2000
        or type(value["preview_digest"]) is not str
        or SHA.fullmatch(value["preview_digest"]) is None
        or type(value["fields"]) is not list
        or value["fields"] not in [["input"], ["input", "output"]]
        or type(value["agent_id"]) is not str
        or not 1 <= len(value["agent_id"]) <= 64
        or type(value["agent_version"]) is not str
        or not 1 <= len(value["agent_version"]) <= 32
    ):
        reject()
    return deepcopy(value)


def wire(body):
    return {key: body[key] for key in WIRE_KEYS}


def validate_receipt(value, body, run, op):
    """Current Runtime request proof plus actual owned completed source, not echoed caller fields."""
    body = valid_body(body)
    proof = value.get("request_binding") if type(value) is dict else None
    if (
        type(proof) is not dict
        or set(proof) != PROOF_KEYS
        or proof["protocol"] != "quality-capture-request-binding-v1"
        or proof["request_id"] != body["request_id"]
        or proof["request_digest"] != digest(wire(body))
        or proof["tenant_id"] != op.tenant
        or proof["subject"] != "human:" + op.user
        or proof["agent_id"] != body["agent_id"]
        or proof["agent_version"] != body["agent_version"]
        or proof["source_run_id"] != body["run_id"]
        or proof["fields"] != body["fields"]
        or type(proof["source_last_seq"]) is not int
        or proof["source_last_seq"] != body["expected_last_seq"]
        or not canonical_uuid(value.get("capture_id"))
        or value.get("agent_id") != body["agent_id"]
        or value.get("source_run_id") != body["run_id"]
        or value.get("preview_digest") != body["preview_digest"]
        or type(value.get("source_digest")) is not str
        or SHA.fullmatch(value["source_digest"]) is None
        or run.get("run_id") != body["run_id"]
        or run.get("agent_id") != body["agent_id"]
        or run.get("agent_version") != body["agent_version"]
        or run.get("subject") != "human:" + op.user
        or run.get("state") != "completed"
        or type(run.get("last_seq")) is not int
        or run["last_seq"] != body["expected_last_seq"]
    ):
        reject("original capture receipt binding changed")
    return value["capture_id"]


async def _snapshot(sid, request, op):
    from . import builder_quality as quality

    if op.role < Role.ADMIN:
        reject("capture recovery denied", 403)
    async with asyncio.timeout(IDENTITY_WALL_SECONDS):
        token, agent, version = await quality.scope(sid, request, op)
    async with db.SessionLocal() as session:
        row = await sessions.owned_session(session, sid, op)
        if (row.agent_id, row.version) != (agent, version):
            reject("capture target changed")
        ref = {field: deepcopy(getattr(row, field)) for field in FIELDS}
    if ref[FIELDS[0]] is not None:
        body = valid_body(ref[FIELDS[2]])
        if (
            body["request_id"] != ref[FIELDS[0]]
            or digest(body) != ref[FIELDS[1]]
            or (body["agent_id"], body["agent_version"]) != (agent, version)
            or (ref[FIELDS[3]] is not None and not canonical_uuid(ref[FIELDS[3]]))
        ):
            reject("original capture reference changed")
    elif any(value is not None for value in ref.values()):
        reject()
    return token, agent, version, ref


async def snapshot(sid, request, op):
    async with asyncio.timeout(IDENTITY_WALL_SECONDS):
        return await _snapshot(sid, request, op)


def conditions(sid, op, ref, agent, version):
    model = db.BuilderSession
    return (
        model.id == sid,
        model.tenant_id == op.tenant,
        model.user_id == op.user,
        model.agent_id == agent,
        model.version == version,
        *(getattr(model, key) == value for key, value in ref.items() if key != FIELDS[2]),
    )


async def reserve(sid, body, request, op):
    body = valid_body(body)
    try:
        # The evidence read may run NLI; it must not sit inside the short CAS budget.
        _, agent, version, before = await snapshot(sid, request, op)
        if (body["agent_id"], body["agent_version"]) != (agent, version):
            reject("capture target changed")
        if before[FIELDS[0]] == body["request_id"] or (before[FIELDS[0]] is not None and before[FIELDS[3]] is None):
            reject("read original capture request before starting another")
        if before[FIELDS[0]] is not None:
            current = await read(sid, request, op)
            if current["can_start_new"] is not True:
                reject("original capture unknown; do not restart")
        async with asyncio.timeout(WALL_SECONDS):
            # Fresh identity/owned target after all expensive evidence awaits.
            if (await snapshot(sid, request, op))[3] != before:
                reject("original capture reference changed")
            async with db.SessionLocal() as session:
                result = await session.execute(
                    update(db.BuilderSession)
                    .where(*conditions(sid, op, before, agent, version))
                    .values(
                        last_capture_intent_request_id=body["request_id"],
                        last_capture_intent_digest=digest(body),
                        last_capture_intent_body=body,
                        last_capture_intent_resolved_id=None,
                    )
                )
                if result.rowcount != 1:
                    reject("original capture reference changed")
                await session.commit()
    except TimeoutError:
        reject("capture registration timed out; preserve original request", 503)


async def _resolve_observed(sid, request_id, value, request, op, observed):
    from . import builder_quality as quality

    _, agent, version, before = observed
    if before[FIELDS[0]] is None or before[FIELDS[0]] != str(request_id):
        return False  # Historical reads never manufacture or replace a durable intent.
    body = before[FIELDS[2]]
    # This current source read has its own ten-second budget, outside CAS15.
    _, run = await quality.capture_source(sid, body["run_id"], request, op)
    capture_id = validate_receipt(value, body, run, op)
    if before[FIELDS[3]] is not None and before[FIELDS[3]] != capture_id:
        reject("original capture receipt identifier changed")
    async with asyncio.timeout(WALL_SECONDS):
        if (await snapshot(sid, request, op))[3] != before:
            reject("original capture reference changed")
        async with db.SessionLocal() as session:
            result = await session.execute(
                update(db.BuilderSession)
                .where(*conditions(sid, op, before, agent, version))
                .values(last_capture_intent_resolved_id=capture_id, last_capture_request_id=body["request_id"])
            )
            if result.rowcount != 1:
                reject("original capture reference changed")
            await session.commit()
    return True


async def resolve(sid, request_id, value, request, op):
    try:
        return await _resolve_observed(sid, request_id, value, request, op, await snapshot(sid, request, op))
    except TimeoutError:
        reject("capture recovery timed out; preserve original request", 503)


async def read(sid, request, op):
    from . import builder_quality as quality

    try:
        async with asyncio.timeout(READ_WALL_SECONDS):
            observed = await snapshot(sid, request, op)
            token, agent, version, before = observed
            result = {
                "protocol": "builder-capture-recovery-v1",
                "session_id": sid,
                "tenant_id": op.tenant,
                "user_id": op.user,
                "agent_id": agent,
                "agent_version": version,
                "request_id": before[FIELDS[0]],
                "request_digest": before[FIELDS[1]],
                "original_request": before[FIELDS[2]],
                "status": "no_request",
                "value": None,
                "no_effect": False,
                "can_start_new": before[FIELDS[0]] is None,
                "authorizes_publication": False,
            }
            if before[FIELDS[0]] is None:
                return result
            result.update(status="unknown", can_start_new=False)
            try:
                value = await quality.call(
                    "/v1/quality/captures/by-request/" + before[FIELDS[0]] + "?include_request_binding=true",
                    token,
                    wall_seconds=quality.CAPTURE_RPC_SECONDS,
                )
            except HTTPException as exc:
                if exc.status_code not in {404, 502, 503}:
                    raise
                if (await snapshot(sid, request, op))[3] != before:
                    reject("original capture reference changed")
                return result
            if not await _resolve_observed(sid, before[FIELDS[0]], value, request, op, observed):
                reject("original capture reference changed")
            result.update(status="verified_current_read", value=value, can_start_new=True)
            return result
    except TimeoutError:
        reject("capture recovery timed out; preserve original request", 503)
