"""Actual read/candidate tools for the protected Runtime Builder ToolBroker.

The sole business ledger remains BuilderSession/Turn/Proposal. This endpoint
cannot save, confirm, publish, create a child Agent or create a proposal itself.
"""

from __future__ import annotations

import asyncio
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field
from sqlalchemy import select

from ai_contract.builder_context_transport import ContextProofUnavailable
from ai_contract.builder_managed_transport import HEADER, tool_payload, verify_packet

from . import builder_capabilities as catalogs
from . import (
    builder_model_profiles,
    builder_rag_candidates,
    builder_rag_candidates_v2,
    builder_rag_candidates_v3,
    builder_rag_discovery_v2,
    builder_rag_discovery_v3,
    builder_sessions,
    db,
)
from . import builder_planning_context as context
from .auth import Operator, Role, require
from .builder_contracts import DraftPayload, canonical_json, payload_digest
from .builder_managed_client import _PROFILE_POLICIES, bound_native, bound_profile, bound_resource
from .capability_catalog import CatalogRoute, _identity, _token

router = APIRouter(prefix="/builder/sessions", route_class=CatalogRoute)
MAX_BYTES = 16384
AUTHORIZATION_WALL_SECONDS = 15


class ToolRequest(builder_sessions.StrictInput):
    run_id: str = Field(pattern=r"^run_[a-f0-9]{20,32}$")
    call_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    definition_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    tool_call: dict
    candidate: DraftPayload | None = None
    compilation_evidence: dict | None = None
    candidate_rejection: Literal["BUILDER_INTENT_REJECTED"] | None = None


class AuthorizationRequest(builder_sessions.StrictInput):
    run_id: str = Field(pattern=r"^run_[a-f0-9]{20,32}$")
    definition_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


async def _is_multiturn(sid, tid, op):
    async with db.SessionLocal() as session:
        turn = await session.get(db.BuilderConversationTurn, tid)
        return bool(turn and turn.session_id == sid and turn.tenant_id == op.tenant and turn.user_id == op.user
                    and isinstance(turn.input, dict) and isinstance(turn.input.get('managed_run'), dict)
                    and turn.input['managed_run'].get('agent_version') in {'managed-builder-v22', 'managed-builder-v24'})


@router.post("/{sid}/managed-authorization/{tid}")
async def authorize(sid: str, tid: str, body: AuthorizationRequest, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    async with db.SessionLocal() as check:
        original = await check.get(db.BuilderConversationTurn, tid)
        if original and original.session_id == sid and original.tenant_id == op.tenant and original.user_id == op.user and (original.input.get('managed_run') or {}).get('agent_version') in {'managed-builder-v24', 'managed-builder-v25'}:
            from importlib import import_module
            authorize_callback = import_module('console_api.builder_multiturn_v25_service' if original.input['managed_run']['agent_version'] == 'managed-builder-v25' else 'console_api.builder_multiturn_v24_service').authorize_callback
            return await authorize_callback(sid, tid, body, request, op)

    """Current delegation check only; no tool observation or state transition."""
    if await _is_multiturn(sid, tid, op):
        from .builder_multiturn_candidate_v1 import authorize_callback
        return await authorize_callback(sid, tid, body, request, op)

    token = _token(request)
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if request.query_params or re.fullmatch(r"[a-f0-9]{32}", tid) is None:
        raise HTTPException(400, "Managed Builder scope override invalid")
    try:
        async with asyncio.timeout(AUTHORIZATION_WALL_SECONDS):
            await _identity(token, op)
            packet = {
                "protocol": "managed-builder-authorization-v1",
                "session_id": sid,
                "turn_id": tid,
                "operator_role": op.role.name,
                "body": body.model_dump(mode="json"),
            }
            try:
                if len(request.headers.getlist(HEADER)) != 1:
                    raise ValueError("One origin proof required")
                verify_packet(request.headers.get(HEADER), packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
            except ContextProofUnavailable as exc:
                raise HTTPException(503, "Managed Builder proof source unavailable") from exc
            except ValueError as exc:
                raise HTTPException(403, "Managed Builder proof invalid") from exc
            initial = payload_digest(await source(sid, tid, body, op))
            await _identity(token, op)
            if payload_digest(await source(sid, tid, body, op)) != initial:
                invalid()
    except TimeoutError as exc:
        raise HTTPException(503, "Managed Builder authorization deadline exceeded") from exc
    return {
        "protocol": "managed-builder-authorization-result-v1",
        "run_id": body.run_id,
        "session_id": sid,
        "turn_id": tid,
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "definition_digest": body.definition_digest,
        "authorized": True,
        "source_digest": initial,
    }


def invalid():
    raise HTTPException(409, "Managed Builder source changed or is no longer active")


_VERSIONED_RAG_PROFILES = {
    "managed-builder-v7",
    "managed-builder-v8",
    "managed-builder-v9",
    "managed-builder-v10",
    "managed-builder-v11",
    "managed-builder-v12",
    "managed-builder-v13",
    "managed-builder-v14",
    "managed-builder-v15",
    "managed-builder-v16",
    "managed-builder-v17",
    "managed-builder-v18",
    "managed-builder-v19",
    "managed-builder-v20",
    "managed-builder-v21",
}
_FOUR_GENERATION_PROFILES = {
    "managed-builder-v10",
    "managed-builder-v11",
    "managed-builder-v12",
    "managed-builder-v13",
    "managed-builder-v14",
    "managed-builder-v15",
    "managed-builder-v16",
    "managed-builder-v17",
    "managed-builder-v18",
    "managed-builder-v19",
    "managed-builder-v20",
    "managed-builder-v21",
}


def checked_call(value, *, managed_version=None, preliminary=False):
    if managed_version is not None and managed_version not in _PROFILE_POLICIES:
        invalid()
    if (
        type(value) is not dict
        or set(value) != {"name", "arguments"}
        or type(value["name"]) is not str
        or type(value["arguments"]) is not dict
    ):
        invalid()
    name, args = value["name"], value["arguments"]
    if managed_version in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21"} or (
        preliminary and name in {"record_requirements", "propose_selection"}
    ):
        from . import builder_staged_tool_validation as staged_validation

        native = args.get("requirements")
        if managed_version == "managed-builder-v18" or (
            preliminary
            and managed_version is None
            and name == "record_requirements"
            and type(native) is dict
            and native.get("protocol") == "builder-staged-native-requirements-v2"
        ):
            from . import builder_staged_tool_validation_v2 as staged_validation
        if managed_version == "managed-builder-v19" or (
            preliminary and managed_version is None and name == "record_requirements"
            and type(native) is dict and native.get("protocol") == "builder-staged-native-requirements-v3"
        ):
            from . import builder_staged_tool_validation_v3 as staged_validation
        # V21/native5 deliberately reuses the immutable v4 source compiler and requirements wire.
        if managed_version in {"managed-builder-v20", "managed-builder-v21"} or (
            preliminary and managed_version is None and name == "record_requirements"
            and type(native) is dict and native.get("protocol") == "builder-staged-native-requirements-v4"
        ):
            from . import builder_staged_tool_validation_v4 as staged_validation
        try:
            call = staged_validation.check_call(value)
            return call["name"], call["arguments"]
        except (ValueError, TypeError, KeyError):
            invalid()
    if name in {"read_current_draft", "discover_models"}:
        if args:
            invalid()
    elif name in {"discover_tools", "discover_rag"}:
        versioned = name == "discover_rag" and managed_version in _VERSIONED_RAG_PROFILES
        expected = {"query", "generation"} if versioned else {"query"}
        shape = set(args) == expected
        if preliminary and name == "discover_rag":
            shape = set(args) in ({"query"}, {"query", "generation"})
        if (
            not shape
            or type(args.get("query")) is not str
            or not args["query"].strip()
            or len(args["query"]) > (1000 if name == "discover_tools" else 2000)
        ):
            invalid()
        generations = (
            {"legacy", "structured_v2", "structured_v3", "structured_14b_v4"}
            if preliminary or managed_version in _FOUR_GENERATION_PROFILES
            else {"legacy", "structured_v2", "structured_v3"}
            if managed_version in {"managed-builder-v8", "managed-builder-v9"}
            else {"legacy", "structured_v2"}
        )
        if "generation" in args and (type(args["generation"]) is not str or args["generation"] not in generations):
            invalid()
    elif name == "propose_intent":
        if set(args) != {"intent"} or type(args["intent"]) is not dict:
            invalid()
    else:
        invalid()
    return name, args


async def source(sid, tid, body, op):
    async with db.SessionLocal() as session:
        target = await builder_sessions.owned_session(session, sid, op)
        if target.agent_id.startswith("platform-builder-"):
            invalid()
        turn = await session.scalar(
            select(db.BuilderConversationTurn).where(
                db.BuilderConversationTurn.id == tid,
                db.BuilderConversationTurn.session_id == sid,
                db.BuilderConversationTurn.tenant_id == op.tenant,
                db.BuilderConversationTurn.user_id == op.user,
            )
        )
        if turn is None:
            raise HTTPException(404, "Managed Builder turn unavailable")
        binding = turn.input.get("managed_run")
        if (
            turn.state != "planning"
            or type(binding) is not dict
            or binding.get("run_id") != body.run_id
            or binding.get("definition_digest") != body.definition_digest
            or binding.get("session_revision") != target.revision
            or target.pending_action_id is not None
        ):
            invalid()
        if (
            binding.get("agent_version") in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21"}
            and type(binding.get("session_revision")) is not int
        ):
            invalid()
        try:
            bound_profile(binding)
            bound_resource(binding)
            bound_native(binding)
            if binding.get("agent_version") in {
                "managed-builder-v14",
                "managed-builder-v15",
                "managed-builder-v16",
                "managed-builder-v17",
                "managed-builder-v18",
                "managed-builder-v19",
                "managed-builder-v20",
                "managed-builder-v21",
            } and (
                type(turn.input.get("planner_input")) is not dict
                or binding.get("planner_input_digest") != payload_digest(turn.input["planner_input"])
            ):
                invalid()
        except ValueError:
            invalid()
        baseline = await builder_sessions.target_baseline(session, op, target.agent_id, target.version)
        if baseline and (baseline.get("harness") == "managed-builder" or "managed_builder" in baseline.get("config", {})):
            invalid()
        if payload_digest(baseline) != binding.get("baseline_digest"):
            invalid()
        # target_baseline awaits database reads. Cancellation may commit on a
        # second connection during that await; never authorize from ORM cache.
        current = (
            await session.execute(
                select(
                    db.BuilderSession.revision,
                    db.BuilderSession.pending_action_id,
                    db.BuilderConversationTurn.state,
                    db.BuilderConversationTurn.input,
                    db.Agent.id.label("target_exists"),
                    select(db.UserAgent.id)
                    .where(
                        db.UserAgent.tenant_id == op.tenant,
                        db.UserAgent.user == op.user,
                        db.UserAgent.agent_id == db.BuilderSession.agent_id,
                    )
                    .exists()
                    .label("assigned"),
                    *(
                        getattr(db.AgentVersion, key).label("baseline_" + key)
                        for key in ("agent_id", "version", "revision", "status", "system_prompt", "model_alias", "harness", "config")
                    ),
                )
                .join(db.BuilderConversationTurn, db.BuilderConversationTurn.session_id == db.BuilderSession.id)
                .outerjoin(
                    db.AgentVersion,
                    (db.AgentVersion.tenant_id == db.BuilderSession.tenant_id)
                    & (db.AgentVersion.agent_id == db.BuilderSession.agent_id)
                    & (db.AgentVersion.version == db.BuilderSession.version),
                )
                .outerjoin(
                    db.Agent, (db.Agent.tenant_id == db.BuilderSession.tenant_id) & (db.Agent.agent_id == db.BuilderSession.agent_id)
                )
                .where(
                    db.BuilderSession.id == sid,
                    db.BuilderSession.tenant_id == op.tenant,
                    db.BuilderSession.user_id == op.user,
                    db.BuilderConversationTurn.id == tid,
                    db.BuilderConversationTurn.tenant_id == op.tenant,
                    db.BuilderConversationTurn.user_id == op.user,
                )
            )
        ).one_or_none()
        if (
            current is None
            or current.state != "planning"
            or current.pending_action_id is not None
            or current.revision != binding.get("session_revision")
            or current.input.get("managed_run") != binding
        ):
            invalid()
        if binding.get("agent_version") in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21"} and payload_digest(
            current.input.get("managed_run")
        ) != payload_digest(binding):
            invalid()
        if binding.get("agent_version") in {
            "managed-builder-v14",
            "managed-builder-v15",
            "managed-builder-v16",
            "managed-builder-v17",
            "managed-builder-v18",
            "managed-builder-v19",
            "managed-builder-v20",
            "managed-builder-v21",
        } and (
            type(current.input.get("planner_input")) is not dict
            or binding.get("planner_input_digest") != payload_digest(current.input["planner_input"])
        ):
            invalid()
        if current.target_exists is not None and op.role == Role.ADMIN and not current.assigned:
            invalid()
        baseline = (
            {
                key: getattr(current, "baseline_" + key)
                for key in ("agent_id", "version", "revision", "status", "system_prompt", "model_alias", "harness", "config")
            }
            if current.baseline_agent_id is not None
            else None
        )
        if payload_digest(baseline) != binding.get("baseline_digest"):
            invalid()
        result = {"agent_id": target.agent_id, "version": target.version, "session_revision": target.revision, "baseline": baseline}
        if binding.get("agent_version") in _VERSIONED_RAG_PROFILES:
            result["managed_version"] = binding["agent_version"]
        if binding.get("agent_version") in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21"}:
            result["planner_input"] = current.input["planner_input"]
        return result


async def dispatch(sid: str, tid: str, body: ToolRequest, request: Request, op: Operator) -> dict:
    async with db.SessionLocal() as check:
        original = await check.get(db.BuilderConversationTurn, tid)
        if original and original.session_id == sid and original.tenant_id == op.tenant and original.user_id == op.user and (original.input.get('managed_run') or {}).get('agent_version') in {'managed-builder-v24', 'managed-builder-v25'}:
            from importlib import import_module
            execute_callback = import_module('console_api.builder_multiturn_v25_service' if original.input['managed_run']['agent_version'] == 'managed-builder-v25' else 'console_api.builder_multiturn_v24_service').execute_callback
            return await execute_callback(sid, tid, body, request, op)
    if await _is_multiturn(sid, tid, op):
        name = body.tool_call.get('name') if isinstance(body.tool_call, dict) else None
        if name in {'record_requirements', 'discover_tools'}:
            from .builder_multiturn_tool_callbacks_v1 import execute_callback
            return await execute_callback(sid, tid, body, request, op)
        if name == 'propose_selection':
            from .builder_multiturn_candidate_v1 import execute_candidate_callback
            return await execute_candidate_callback(sid, tid, body, request, op)
        if name in {'read_current_draft', 'discover_models', 'discover_rag'}:
            from .builder_multiturn_resource_callbacks_v1 import execute_callback
            return await execute_callback(sid, tid, body, request, op)
        invalid()

    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if request.query_params or re.fullmatch(r"[a-f0-9]{32}", tid) is None:
        raise HTTPException(400, "Managed Builder scope overrides are not accepted")
    name, args = checked_call(body.tool_call, preliminary=True)
    if len(canonical_json(body.model_dump(mode="json")).encode()) > 32768:
        raise HTTPException(422, "Managed Builder tool input exceeds budget")
    if (name in {"propose_intent", "propose_selection"}) != (body.candidate is not None or body.candidate_rejection is not None):
        invalid()
    if body.candidate is not None and body.candidate_rejection is not None:
        invalid()
    if name not in {"propose_intent", "propose_selection", "record_requirements"} and body.compilation_evidence is not None:
        invalid()
    token = _token(request)
    try:
        async with asyncio.timeout(35):
            async with asyncio.timeout(5):
                await _identity(token, op)
            packet = tool_payload(body.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
            try:
                if len(request.headers.getlist(HEADER)) != 1:
                    raise ValueError("One origin proof required")
                verify_packet(request.headers.get(HEADER), packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
            except ContextProofUnavailable as exc:
                raise HTTPException(503, "Managed Builder origin proof unavailable") from exc
            except ValueError as exc:
                raise HTTPException(403, "Managed Builder origin proof invalid") from exc
            initial = await source(sid, tid, body, op)
            name, args = checked_call(body.tool_call, managed_version=initial.get("managed_version"))
            if name == "read_current_draft":
                baseline = initial["baseline"]
                result = {
                    "baseline": {key: baseline[key] for key in ("system_prompt", "model_alias", "harness", "config")} if baseline else None
                }
            elif name == "record_requirements":
                from . import builder_staged_tool_validation as staged_validation

                if initial.get("managed_version") == "managed-builder-v18":
                    from . import builder_staged_tool_validation_v2 as staged_validation
                elif initial.get("managed_version") == "managed-builder-v19":
                    from . import builder_staged_tool_validation_v3 as staged_validation
                elif initial.get("managed_version") in {"managed-builder-v20", "managed-builder-v21"}:
                    from . import builder_staged_tool_validation_v4 as staged_validation
                envelope = body.compilation_evidence
                if (
                    initial.get("managed_version") not in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21"}
                    or type(envelope) is not dict
                    or set(envelope) != {"protocol", "record_result"}
                    or envelope["protocol"] != "builder-staged-callback-v1"
                ):
                    invalid()
                try:
                    staged_validation.validate_record(args, envelope["record_result"], initial["planner_input"])
                except (ValueError, TypeError, KeyError):
                    invalid()
                result = envelope["record_result"]
            elif name == "propose_selection":
                from . import builder_staged_tool_validation as staged_validation

                if initial.get("managed_version") == "managed-builder-v18":
                    from . import builder_staged_tool_validation_v2 as staged_validation
                elif initial.get("managed_version") == "managed-builder-v19":
                    from . import builder_staged_tool_validation_v3 as staged_validation
                elif initial.get("managed_version") in {"managed-builder-v20", "managed-builder-v21"}:
                    from . import builder_staged_tool_validation_v4 as staged_validation
                if (
                    initial.get("managed_version") not in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21"}
                    or body.candidate is None
                    or body.candidate_rejection is not None
                ):
                    invalid()
                try:
                    candidate = staged_validation.validate_candidate(
                        args, body.candidate.model_dump(mode="json"), body.compilation_evidence, initial["planner_input"]
                    )
                except (ValueError, TypeError, KeyError):
                    invalid()
                if candidate["harness"] == "managed-builder" or "managed_builder" in candidate["config"]:
                    invalid()
                result = {
                    "candidate": candidate,
                    "candidate_digest": payload_digest(candidate),
                    "confirmable": False,
                    "executes_actions": False,
                }
            elif name == "discover_tools":
                value = await catalogs.tools(
                    sid, context.scoped_request(request, {"query": args["query"], "limit": 5}), args["query"], 5, op
                )
                result = context.project(value, "tools")
            elif name == "discover_models":
                value = await builder_model_profiles.profiles(sid, context.scoped_request(request, {}), op)
                result = context.project_models(value, sid, op, initial["agent_id"], initial["version"])
            elif name == "discover_rag":
                if initial.get("managed_version") in _VERSIONED_RAG_PROFILES:
                    candidate_reader = (
                        builder_rag_candidates_v3 if initial["managed_version"] in _FOUR_GENERATION_PROFILES else builder_rag_candidates_v2
                    )
                    discovery_wrapper = (
                        builder_rag_discovery_v3 if initial["managed_version"] in _FOUR_GENERATION_PROFILES else builder_rag_discovery_v2
                    )
                    try:
                        value = await candidate_reader.build_candidates(
                            sid, context.scoped_request(request, {}), op, generation=args["generation"], query=args["query"]
                        )
                    except HTTPException as exc:
                        if exc.status_code != 409 or exc.detail != {"code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS"}:
                            raise
                        observed = {
                            "protocol": "managed-builder-rag-selection-required-v1",
                            "status": "selection_required",
                            "items": [],
                            "complete": False,
                            "selection_is_authorization": False,
                            "reason_code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS",
                        }
                        result = discovery_wrapper.wrap_observation(observed, generation=args["generation"])
                    else:
                        result = candidate_reader.planning_observation(
                            value, sid=sid, agent=initial["agent_id"], version=initial["version"], op=op, generation=args["generation"]
                        )
                else:
                    try:
                        value = await builder_rag_candidates.build_candidates(sid, context.scoped_request(request, {}), op, args["query"])
                    except HTTPException as exc:
                        if exc.status_code != 409 or exc.detail != {"code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS"}:
                            raise
                        result = {
                            "protocol": "managed-builder-rag-selection-required-v1",
                            "status": "selection_required",
                            "items": [],
                            "complete": False,
                            "selection_is_authorization": False,
                            "reason_code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS",
                        }
                    else:
                        result = builder_rag_candidates.planning_observation(
                            value, sid=sid, agent=initial["agent_id"], version=initial["version"], op=op
                        )
            else:
                # Runtime compiled the actual semantic tool input; this service
                # only returns a candidate for the caller's later atomic proposal.
                if body.compilation_evidence != args["intent"]:
                    invalid()
                if body.candidate_rejection is not None:
                    result = {
                        "candidate_rejected": True,
                        "reason_code": body.candidate_rejection,
                        "candidate": None,
                        "original_intent": args["intent"],
                        "intent_digest": payload_digest(args["intent"]),
                        "confirmable": False,
                        "executes_actions": False,
                    }
                else:
                    candidate = body.candidate.model_dump(mode="json")
                    if candidate["harness"] == "managed-builder" or "managed_builder" in candidate["config"]:
                        invalid()
                    result = {
                        "candidate": candidate,
                        "candidate_digest": payload_digest(candidate),
                        "model_intent": args["intent"],
                        "intent_digest": payload_digest(args["intent"]),
                        "confirmable": False,
                        "executes_actions": False,
                    }
            async with asyncio.timeout(5):
                await _identity(token, op)
            if payload_digest(await source(sid, tid, body, op)) != payload_digest(initial):
                invalid()
            response = {
                "protocol": "managed-builder-tool-observation-v1",
                "session_id": sid,
                "turn_id": tid,
                "run_id": body.run_id,
                "tenant_id": op.tenant,
                "subject": "human:" + op.user,
                "definition_digest": body.definition_digest,
                "tool_name": name,
                "result": result,
                "result_digest": payload_digest(result),
            }
            if len(canonical_json(response).encode()) > MAX_BYTES:
                raise HTTPException(503, "Managed Builder observation exceeds budget")
            return response
    except TimeoutError as exc:
        raise HTTPException(503, "Managed Builder tool deadline exceeded; read the original run") from exc


@router.post("/{sid}/managed-tools/{tid}")
async def callback(sid: str, tid: str, body: ToolRequest, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    return await dispatch(sid, tid, body, request, op)
