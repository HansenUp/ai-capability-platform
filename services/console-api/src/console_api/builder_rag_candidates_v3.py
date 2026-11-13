"""Future V10 owned-session explicit generation reader; not registered standalone."""

import asyncio
import hashlib
from copy import deepcopy

import httpx
from fastapi import HTTPException

from . import builder_rag_candidates as legacy
from . import builder_rag_discovery_v3 as wrapper
from . import builder_rag_profiles as profiles
from . import builder_sessions as sessions
from . import db
from .auth import Role
from .capability_catalog import _identity, _runtime_base

_transport = None
WALL_SECONDS = 30


def invalid():
    raise HTTPException(502, "Versioned RAG candidate response invalid")


def content(value, *, generation):
    if (
        type(value) is not dict
        or set(value) != {"document", "items", "unavailable"}
        or type(value["items"]) is not list
        or len(value["items"]) > 2
        or type(value["unavailable"]) is not list
        or len(value["unavailable"]) > 2
    ):
        invalid()
    document = None if value["document"] is None else legacy.metadata(value["document"])
    modes, refs = set(), set()
    for item in value["items"]:
        if type(item) is not dict or set(item) != {"profile_ref", "profile"} or document is None:
            invalid()
        profile = wrapper.profile(item["profile"], generation=generation)
        digest = hashlib.sha256(legacy.canonical(profile).encode()).hexdigest()
        if item["profile_ref"] != digest or digest in refs or profile["mode"] in modes or profile["document"] != document:
            invalid()
        refs.add(digest)
        modes.add(profile["mode"])
    for missing in value["unavailable"]:
        if (
            type(missing) is not dict
            or set(missing) != {"mode", "code"}
            or type(missing["mode"]) is not str
            or missing["mode"] not in legacy.MODES
            or missing["mode"] in modes
            or missing["code"] != ("RAG_DOCUMENT_UNAVAILABLE" if document is None else "RAG_TEMPLATE_UNAVAILABLE")
        ):
            invalid()
        modes.add(missing["mode"])
    if modes != legacy.MODES:
        invalid()
    if len(legacy.canonical(value["items"]).encode()) > 6144:
        raise HTTPException(503, {"code": "RAG_CANDIDATES_EXCEEDED"})
    return value


def project(value, op, *, generation):
    if (
        type(value) is not dict
        or set(value) != {"protocol", "document", "items", "unavailable", "complete", "selection_is_authorization", "evidence"}
        or value["protocol"] != "builder-rag-candidate-profiles-v1"
        or value["complete"] is not False
        or value["selection_is_authorization"] is not False
    ):
        invalid()
    evidence = value["evidence"]
    if (
        type(evidence) is not dict
        or set(evidence)
        != {"scope_id", "tenant_id", "subject", "checks", "local_synthetic_only", "executes_actions", "context_is_authorization"}
        or not legacy.sha(evidence["scope_id"])
        or evidence["tenant_id"] != op.tenant
        or evidence["subject"] != "human:" + op.user
        or evidence["checks"] != {}
        or evidence["local_synthetic_only"] is not True
        or evidence["executes_actions"] is not False
        or evidence["context_is_authorization"] is not False
    ):
        invalid()
    return content({key: value[key] for key in ("document", "items", "unavailable")}, generation=generation)


def planning_observation(value, *, sid, agent, version, op, generation):
    fields = {
        "protocol",
        "session_id",
        "tenant_id",
        "user_id",
        "agent_id",
        "version",
        "document",
        "items",
        "unavailable",
        "available",
        "complete",
        "selection_is_authorization",
    }
    if (
        op.role < Role.ADMIN
        or type(value) is not dict
        or set(value) != fields
        or value["protocol"] != "builder-session-rag-candidate-profiles-v3"
        or (value["session_id"], value["tenant_id"], value["user_id"], value["agent_id"], value["version"])
        != (sid, op.tenant, op.user, agent, version)
        or value["complete"] is not False
        or value["selection_is_authorization"] is not False
        or type(value["available"]) is not bool
        or value["available"] != bool(value["items"])
    ):
        invalid()
    content({key: value[key] for key in ("document", "items", "unavailable")}, generation=generation)
    context = {
        "protocol": "builder-rag-planning-context-v1",
        "status": "verified_matches" if value["items"] else "no_verified_matches",
        "items": deepcopy(value["items"]),
        "complete": False,
        "selection_is_authorization": False,
    }
    context["context_digest"] = hashlib.sha256(legacy.canonical(context).encode()).hexdigest()
    return wrapper.wrap_observation(context, generation=generation)


async def build_candidates(sid, request, op, *, generation, query):
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if (
        type(generation) is not str
        or generation not in {"legacy", "structured_v2", "structured_v3", "structured_14b_v4"}
        or type(query) is not str
        or not 1 <= len(query) <= 2000
        or not query.strip()
    ):
        raise HTTPException(422, "Explicit generation selector and original bounded query required")
    if request.query_params:
        raise HTTPException(400, "Caller scope or catalog overrides rejected")
    try:
        async with asyncio.timeout(WALL_SECONDS):
            token, agent, version = await profiles.target(sid, request, op, set())
            async with httpx.AsyncClient(timeout=27, transport=_transport, follow_redirects=False) as client:
                reply = await client.get(
                    _runtime_base() + "/v1/builder/rag/candidate-profiles-v3",
                    headers={"Authorization": "Bearer " + token},
                    params={"generation": generation, "query": query},
                )
            if reply.status_code != 200:
                if legacy._ambiguous_source(reply):
                    raise HTTPException(409, {"code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS"})
                raise HTTPException(
                    reply.status_code if reply.status_code in {401, 403, 404, 409, 422, 503} else 502,
                    "Current versioned RAG source refused; no fallback",
                )
            if len(reply.content) > 16384:
                raise HTTPException(503, {"code": "RAG_CANDIDATES_EXCEEDED"})
            value = project(reply.json(), op, generation=generation)
            await _identity(token, op)
            async with db.SessionLocal() as session:
                current = await sessions.owned_session(session, sid, op)
                if (current.agent_id, current.version) != (agent, version):
                    raise HTTPException(409, "Current session target changed")
            result = {
                "protocol": "builder-session-rag-candidate-profiles-v3",
                "session_id": sid,
                "tenant_id": op.tenant,
                "user_id": op.user,
                "agent_id": agent,
                "version": version,
                **value,
                "available": bool(value["items"]),
                "complete": False,
                "selection_is_authorization": False,
            }
            if len(legacy.canonical(result).encode()) > 16384:
                raise HTTPException(503, {"code": "RAG_CANDIDATES_EXCEEDED"})
            return result
    except TimeoutError:
        raise HTTPException(503, {"code": "RAG_CANDIDATES_TIMEOUT"}) from None
    except (httpx.HTTPError, ValueError, TypeError, RecursionError):
        raise HTTPException(502, "Current versioned RAG source unavailable") from None
