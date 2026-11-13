"""V22 actual read/model/RAG callbacks with complete original-human source checks.

Explicit version-only service; parent owns route registration. No Runtime import,
state transition, catalog-as-human authorization, model execution or ACL cache.
"""

from __future__ import annotations

import asyncio
import re
from copy import deepcopy

from fastapi import HTTPException

from ai_contract import builder_human_sources_v1 as sources
from ai_contract.builder_context_transport import ContextProofUnavailable
from ai_contract.builder_managed_transport import HEADER, tool_payload, verify_packet
from console_api import builder_model_profiles, builder_rag_candidates_v3, builder_rag_discovery_v3
from console_api import builder_multiturn_tool_callbacks_v1 as records
from console_api import builder_planning_context as context
from console_api.auth import Role
from console_api.capability_catalog import _identity, _token

WALL_SECONDS = 35


def _require(value):
    if not value:
        raise HTTPException(409, "Managed resource call or source is invalid")


async def execute_callback(sid, tid, body, request, op):
    """Original signed calls only; source checks apply equally to all three tools."""
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if request.query_params or re.fullmatch(r"[a-f0-9]{32}", tid) is None:
        raise HTTPException(400, "Managed scope overrides are not accepted")
    call = body.tool_call
    _require(
        type(call) is dict
        and set(call) == {"name", "arguments"}
        and type(call["name"]) is str
        and call["name"] in {"read_current_draft", "discover_models", "discover_rag"}
        and type(call["arguments"]) is dict
        and body.candidate is None
        and body.candidate_rejection is None
    )
    if len(sources.canonical(body.model_dump(mode="json")).encode()) > sources.MAX_BYTES:
        raise HTTPException(422, "Managed callback exceeds source budget")
    name, args = call["name"], call["arguments"]
    token = _token(request)
    packet = tool_payload(body.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
    try:
        async with asyncio.timeout(WALL_SECONDS):
            await _identity(token, op)
            try:
                if len(request.headers.getlist(HEADER)) != 1:
                    raise ValueError("One origin proof required")
                verify_packet(request.headers.get(HEADER), packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
            except ContextProofUnavailable as exc:
                raise HTTPException(503, "Managed origin proof unavailable") from exc
            except ValueError as exc:
                raise HTTPException(403, "Managed origin proof invalid") from exc
            initial = await records._fresh(sid, tid, body, op)
            scope = initial["bundle"]["scope"]
            if name == "read_current_draft":
                _require(args == {} and body.compilation_evidence is None)
                result = {"baseline": deepcopy(initial["planner_input"]["baseline"])}
            else:
                record = records._record_envelope(body, initial, discovery=True)
                if name == "discover_models":
                    _require(args == {} and record["execution"] == "standalone" and record["rag_generation"] is None)
                    value = await builder_model_profiles.profiles(sid, context.scoped_request(request, {}), op)
                    result = context.project_models(value, sid, op, scope["agent_id"], scope["version"])
                else:
                    generation = record["rag_generation"]
                    _require(record["execution"] == "rag" and generation is not None)
                    strategy = "legacy" if generation == "keyword" else generation
                    expected = {"query": initial["planner_input"]["message"], "generation": strategy}
                    _require(sources.canonical(args) == sources.canonical(expected))
                    try:
                        value = await builder_rag_candidates_v3.build_candidates(
                            sid, context.scoped_request(request, {}), op, generation=strategy, query=args["query"]
                        )
                    except HTTPException as exc:
                        if exc.status_code != 409 or exc.detail != {"code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS"}:
                            raise
                        result = builder_rag_discovery_v3.wrap_observation(
                            {
                                "protocol": "managed-builder-rag-selection-required-v1",
                                "status": "selection_required",
                                "items": [],
                                "complete": False,
                                "selection_is_authorization": False,
                                "reason_code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS",
                            },
                            generation=strategy,
                        )
                    else:
                        result = builder_rag_candidates_v3.planning_observation(
                            value, sid=sid, agent=scope["agent_id"], version=scope["version"], op=op, generation=strategy
                        )
            await _identity(token, op)
            current = await records._fresh(sid, tid, body, op)
            if sources.canonical(initial) != sources.canonical(current):
                records.invalid()
    except sources.SourceError as exc:
        raise HTTPException(409, "Managed resource source changed or is invalid") from exc
    except TimeoutError as exc:
        raise HTTPException(503, "Managed resource verification deadline exceeded") from exc
    return {
        "protocol": "managed-builder-tool-observation-v1",
        "session_id": sid,
        "turn_id": tid,
        "run_id": body.run_id,
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "definition_digest": body.definition_digest,
        "tool_name": name,
        "result": result,
        "result_digest": sources.digest(result),
    }
