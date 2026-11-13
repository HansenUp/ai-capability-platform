"""Private signed v5 Runtime admission and current-source callback.

The original Console Turn is persisted before dispatch; this adapter never saves
or confirms a draft. The ordinary human Action remains the sole write authority.
"""

import re
from copy import deepcopy

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, update

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v5 as semantic
from ai_contract.builder_managed_transport import HEADER, sign_packet, verify_packet
from console_api import builder_sessions as sessions
from console_api import db
from console_api.auth import Operator, Role, require
from console_api.builder_contracts import payload_digest
from console_api.capability_catalog import CatalogRoute, _identity, _runtime_base, _token

REQUEST_KEY = "semantic_managed_request_v1"
PARENT_KEY = "semantic_managed_parent_v1"
router = APIRouter(prefix="/builder/semantic/sessions", route_class=CatalogRoute)
_transport = None


async def planning_evidence_packet(sid, tid, token, op):
    """Authorize an original planning Turn, never a caller-selected Run ID."""
    from console_api import builder_semantic_versions_v1 as versions

    await _identity(token, op)
    async with db.SessionLocal() as s:
        owner = await sessions.owned_session(s, sid, op)
        turn = await s.scalar(
            select(db.BuilderConversationTurn).where(
                db.BuilderConversationTurn.id == tid,
                db.BuilderConversationTurn.session_id == sid,
                db.BuilderConversationTurn.tenant_id == op.tenant,
                db.BuilderConversationTurn.user_id == op.user,
            )
        )
        if turn is None or type(turn.input) is not dict:
            raise HTTPException(404, "Original planning turn unavailable")
        try:
            selected = versions.of_turn(turn.input)
        except ValueError as exc:
            raise HTTPException(409, "Original planning contract changed") from exc
        if selected.PROTOCOL not in {versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}:
            raise HTTPException(409, "This original turn has no private managed planning Run")
        original = deepcopy(turn.input.get(REQUEST_KEY))
        if (
            type(original) is not dict
            or type(original.get("binding")) is not dict
            or original.get("protocol") != "builder-semantic-managed-start-v1"
            or type(original.get("run_id")) is not str
            or re.fullmatch(r"run_[a-f0-9]{20,32}", original["run_id"]) is None
        ):
            raise HTTPException(409, "Original planning dispatch receipt unavailable")
        bound = original["binding"]
        bundle = bound.get("bundle")
        scope = bundle.get("scope") if type(bundle) is dict else None
        if (
            type(scope) is not dict
            or bound.get("phase") != "planning"
            or bound.get("session_id") != sid
            or bound.get("turn_id") != tid
            or bound.get("operator_role") != op.role.name
            or bound.get("contract_digest") != selected.contract_digest()
            or bound.get("extract_protocol", versions.V5) != selected.PROTOCOL
            or scope.get("tenant_id") != op.tenant
            or scope.get("user_id") != op.user
            or scope.get("agent_id") != owner.agent_id
            or scope.get("version") != owner.version
        ):
            raise HTTPException(409, "Original planning scope changed")
        return original, {"agent_id": owner.agent_id, "version": owner.version, "semantic_protocol": selected.PROTOCOL}


@router.get("/{sid}/turns/{tid}/runtime-evidence")
async def inspect_planning(sid: str, tid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    if request.query_params:
        raise HTTPException(422, "Planning evidence accepts no caller Run or scope overrides")
    token = _token(request)
    original, target = await planning_evidence_packet(sid, tid, token, op)
    packet = {"protocol": "builder-semantic-managed-inspect-v1", "run_id": original["run_id"], "session_id": sid, "turn_id": tid}
    try:
        value = await rpc(packet, token, op, path="/v1/builder/semantic-managed-runs/inspect")
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "Original signed planning evidence unavailable") from exc
    expected = {
        "protocol": "builder-semantic-managed-result-v1",
        "run_id": original["run_id"],
        "agent_version": "semantic-builder-" + target["semantic_protocol"].rsplit("-", 1)[-1] + "-planning",
        "phase": "planning",
        "session_id": sid,
        "turn_id": tid,
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "input_digest": sources.digest(original["binding"]),
        "creates_run": True,
        "authorizes_actions": False,
    }
    try:
        serialized_size = len(sources.canonical(value))
    except (ValueError, TypeError, RecursionError) as exc:
        raise HTTPException(502, "Original signed planning evidence is not bounded JSON") from exc
    if (
        type(value) is not dict
        or any(type(value.get(k)) is not type(v) or value.get(k) != v for k, v in expected.items())
        or value.get("state") not in {"submitted", "working", "completed", "failed", "canceled"}
        or type(value.get("model_evidence")) is not list
        or serialized_size > 2 * 1024 * 1024
    ):
        raise HTTPException(502, "Original signed planning evidence binding differs")
    after, after_target = await planning_evidence_packet(sid, tid, token, op)
    if sources.canonical(after) != sources.canonical(original) or sources.canonical(after_target) != sources.canonical(target):
        raise HTTPException(409, "Original planning source changed during evidence read")
    return {
        "protocol": "builder-semantic-planning-evidence-v1",
        "session_id": sid,
        "turn_id": tid,
        "run_id": original["run_id"],
        **target,
        "tenant_id": op.tenant,
        "user_id": op.user,
        "original_binding_canonical": sources.canonical(original["binding"]),
        "runtime": value,
        "read_only": True,
        "creates_run": False,
        "authorizes_actions": False,
    }


def values(baseline):
    return {k: deepcopy(baseline[k]) for k in semantic.FIELDS} if baseline is not None else None


def build_request(bundle, baseline, context, role, protocol=semantic.PROTOCOL):
    from console_api import builder_semantic_versions_v1

    selected = builder_semantic_versions_v1.get(protocol)
    binding = {
        "protocol": "builder-semantic-managed-input-v1",
        "phase": "planning",
        "session_id": bundle["scope"]["session_id"],
        "turn_id": bundle["current_turn_id"],
        "operator_role": role,
        "bundle": bundle,
        "baseline": values(baseline),
        "context": context,
        "contract_digest": selected.contract_digest(),
        "confirmation": None,
    }
    if protocol != semantic.PROTOCOL:
        binding["extract_protocol"] = protocol
    rid = "run_" + sources.digest({"purpose": "semantic-v5-planning", "binding": binding})[:24]
    return {"protocol": "builder-semantic-managed-start-v1", "run_id": rid, "binding": binding}


async def rpc(packet, token, op, *, path="/v1/builder/semantic-managed-runs"):
    sid = packet.get("session_id") or packet["binding"]["session_id"]
    proof = sign_packet(packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
    async with httpx.AsyncClient(transport=_transport, timeout=150, follow_redirects=False) as client:
        response = await client.post(_runtime_base() + path, headers={"Authorization": "Bearer " + token, HEADER: proof}, json=packet)
    if response.status_code != 200:
        status = response.status_code if response.status_code in {401, 403, 404, 409, 422, 503} else 502
        raise HTTPException(status, "Original semantic Runtime result unavailable; inspect original request")
    value = response.json()
    verify_packet(response.headers.get(HEADER), value, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
    return value


async def extract(packet, token, op):
    value = await rpc(packet, token, op)
    bound = packet["binding"]
    from console_api import builder_semantic_versions_v1

    semantic = builder_semantic_versions_v1.get(bound.get("extract_protocol", "builder-semantic-extract-v5"))
    if (
        value.get("protocol") != "builder-semantic-managed-result-v1"
        or value.get("run_id") != packet["run_id"]
        or value.get("agent_version") != "semantic-builder-" + semantic.PROTOCOL.rsplit("-", 1)[-1] + "-planning"
        or value.get("phase") != "planning"
        or value.get("state") != "completed"
        or value.get("input_digest") != sources.digest(bound)
        or value.get("tenant_id") != op.tenant
        or value.get("subject") != "human:" + op.user
        or value.get("session_id") != bound["session_id"]
        or value.get("turn_id") != bound["turn_id"]
        or value.get("creates_run") is not True
        or value.get("authorizes_actions") is not False
    ):
        raise ValueError("Original semantic Runtime source differs")
    observed = value["result"]
    if observed.get("protocol") != semantic.PROTOCOL or observed.get("authorizes_actions") is not False:
        raise ValueError("Original semantic Runtime extraction unavailable")
    return {
        "protocol": semantic.PROTOCOL,
        "source_bundle_digest": sources.digest(bound["bundle"]),
        "semantic_contract_digest": semantic.contract_digest(),
        "outcome": "completed",
        "creates_run": True,
        "authorizes_actions": False,
        **observed,
        "runtime_evidence": value,
    }


class SourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    protocol: str
    purpose: str
    direction: str
    session_id: str
    turn_id: str
    run_id: str
    source_bundle_digest: str
    contract_digest: str
    operator_role: str


@router.post("/{sid}/turns/{tid}/runtime-source")
async def runtime_source(
    sid: str, tid: str, body: SourceRequest, request: Request, response: Response, op: Operator = Depends(require(Role.ADMIN))
):
    packet = body.model_dump()
    if (
        request.query_params
        or len(request.headers.getlist(HEADER)) != 1
        or (body.protocol, body.purpose, body.direction) != ("builder-semantic-source-request-v1", "semantic-current-source", "request")
        or body.session_id != sid
        or body.turn_id != tid
        or body.operator_role != op.role.name
    ):
        raise HTTPException(403, "Semantic source packet invalid")
    try:
        verify_packet(request.headers.get(HEADER), packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
    except ValueError:
        raise HTTPException(403, "Semantic source proof invalid") from None
    from console_api import builder_human_source_reader_v1 as reader
    from console_api import builder_semantic_service_v1 as service

    await _identity(_token(request), op)
    context = await service.current_context(sid, request, op)
    async with db.SessionLocal() as s:
        await sessions.owned_session(s, sid, op)
        turn = await s.scalar(
            select(db.BuilderConversationTurn).where(
                db.BuilderConversationTurn.id == tid,
                db.BuilderConversationTurn.session_id == sid,
                db.BuilderConversationTurn.tenant_id == op.tenant,
                db.BuilderConversationTurn.user_id == op.user,
            )
        )
        if (
            turn is None
            or turn.state != "planning"
            or turn.input.get("semantic_extract_protocol")
            not in {
                "builder-semantic-extract-v5",
                "builder-semantic-extract-v6",
                "builder-semantic-extract-v7",
                "builder-semantic-extract-v8",
                "builder-semantic-extract-v9",
            }
        ):
            raise HTTPException(409, "Original planning source unavailable")
        from console_api import builder_semantic_versions_v1

        try:
            selected = builder_semantic_versions_v1.of_turn(turn.input)
        except ValueError as exc:
            raise HTTPException(409, "Original semantic contract changed; no new source proof") from exc
        original = turn.input.get(REQUEST_KEY)
        if (
            type(original) is not dict
            or original.get("run_id") != body.run_id
            or original["binding"]["contract_digest"] != body.contract_digest
            or body.contract_digest != selected.contract_digest()
            or sources.digest(original["binding"]["bundle"]) != body.source_bundle_digest
        ):
            raise HTTPException(409, "Original Run source binding changed")
        bundle = await reader.read_source_bundle(s, sid, tid, op)
        baseline = await sessions.target_baseline(s, op, bundle["scope"]["agent_id"], bundle["scope"]["version"])
        if (
            bundle != original["binding"]["bundle"]
            or values(baseline) != original["binding"]["baseline"]
            or context != original["binding"]["context"]
            or original["binding"]["operator_role"] != op.role.name
        ):
            raise HTTPException(409, "Current semantic source changed")
    await _identity(_token(request), op)
    latest_context = await service.current_context(sid, request, op)
    async with db.SessionLocal() as fresh:
        latest_bundle = await reader.read_source_bundle(fresh, sid, tid, op)
        latest_baseline = await sessions.target_baseline(fresh, op, bundle["scope"]["agent_id"], bundle["scope"]["version"])
        if latest_bundle != bundle or values(latest_baseline) != values(baseline) or latest_context != context:
            raise HTTPException(409, "Current semantic source or resource authorization changed")
    result = {
        "protocol": "builder-semantic-source-response-v1",
        "purpose": "semantic-current-source",
        "direction": "response",
        "request": packet,
        "bundle": bundle,
        "baseline": values(baseline),
        "context": context,
    }
    response.headers[HEADER] = sign_packet(result, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
    return result


async def consumer_packet(sid: str, tid: str, request: Request, op: Operator):
    # Starts only a deterministic read-only child Run. No new model, save or
    # subsequent operation authorization is inferred from this explicit action.
    from console_api import builder_confirmation_observation_v1 as observation

    token = _token(request)
    await _identity(token, op)
    async with db.SessionLocal() as s:
        owner = await sessions.owned_session(s, sid, op)
        turn = await s.scalar(
            select(db.BuilderConversationTurn).where(
                db.BuilderConversationTurn.id == tid,
                db.BuilderConversationTurn.session_id == sid,
                db.BuilderConversationTurn.tenant_id == op.tenant,
                db.BuilderConversationTurn.user_id == op.user,
            )
        )
        if (
            turn is None
            or turn.input.get("semantic_extract_protocol")
            not in {
                "builder-semantic-extract-v5",
                "builder-semantic-extract-v6",
                "builder-semantic-extract-v7",
                "builder-semantic-extract-v8",
                "builder-semantic-extract-v9",
            }
            or type(turn.result) is not dict
        ):
            raise HTTPException(404, "Original v5 confirmation unavailable")
        original = turn.input.get(REQUEST_KEY)
        aid = turn.result.get("action_id")
        action = await sessions.owned_action(s, sid, aid, op)
        if type(original) is not dict:
            raise HTTPException(409, "Original v5 Runtime request missing")
        expected = {
            "tenant_id": op.tenant,
            "user_id": op.user,
            "session_id": sid,
            "turn_id": tid,
            "parent_run_id": original["run_id"],
            "action_id": aid,
            "payload_digest": action.payload_digest,
            "candidate_digest": payload_digest(action.payload["call"]["arguments"]),
            "agent_id": owner.agent_id,
            "version": owner.version,
        }
        if original["binding"]["operator_role"] != op.role.name:
            raise HTTPException(409, "Original role changed")
    observed = await observation.observe(
        sid,
        aid,
        tid,
        request=request,
        op=op,
        expected_payload_digest=expected["payload_digest"],
        expected_parent_run_id=expected["parent_run_id"],
    )
    if observed["state"] != "completed":
        raise HTTPException(409, "Original human save has not completed unchanged")
    binding = {**deepcopy(original["binding"]), "phase": "confirmation", "confirmation": expected}
    rid = "run_" + sources.digest({"purpose": "semantic-v5-confirmation", "binding": binding})[:24]
    return {"protocol": "builder-semantic-managed-start-v1", "run_id": rid, "binding": binding}


def validate_consumer_result(value, packet, op):
    binding = packet["binding"]
    expected = binding["confirmation"]
    if (
        type(value) is not dict
        or value.get("protocol") != "builder-semantic-managed-result-v1"
        or value.get("run_id") != packet["run_id"]
        or value.get("input_digest") != sources.digest(binding)
        or value.get("session_id") != binding["session_id"]
        or value.get("turn_id") != binding["turn_id"]
        or value.get("tenant_id") != op.tenant
        or value.get("subject") != "human:" + op.user
        or value.get("agent_version")
        != "semantic-builder-" + binding.get("extract_protocol", "builder-semantic-extract-v5").rsplit("-", 1)[-1] + "-confirmation"
        or value.get("phase") != "confirmation"
        or value.get("state") != "completed"
        or value.get("creates_run") is not True
        or value.get("authorizes_actions") is not False
    ):
        raise HTTPException(409, "Original confirmation Runtime result differs")
    result = value.get("result")
    if (
        type(result) is not dict
        or result.get("protocol") != "builder-confirmation-result-consumed-v1"
        or result.get("run_id") != packet["run_id"]
        or result.get("parent_run_id") != expected["parent_run_id"]
        or result.get("action_id") != expected["action_id"]
        or result.get("same_run_resume") is not False
        or result.get("authorizes_actions") is not False
        or result.get("executes_actions") is not False
        or type(result.get("saved_revision")) is not int
        or result["saved_revision"] != binding["bundle"]["scope"]["agent_revision"] + 1
    ):
        raise HTTPException(409, "Original confirmation result binding differs")
    return value


CONSUMER_KEY = "semantic_confirmation_consumer_request_v1"


@router.post("/{sid}/turns/{tid}/confirmation-consumer")
async def consume_confirmation(sid: str, tid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    packet = await consumer_packet(sid, tid, request, op)
    async with db.SessionLocal() as s:
        await sessions.owned_session(s, sid, op)
        turn = await s.get(db.BuilderConversationTurn, tid)
        if turn is None or turn.session_id != sid or turn.tenant_id != op.tenant or turn.user_id != op.user:
            raise HTTPException(404, "Original turn unavailable")
        original = deepcopy(turn.input)
        if CONSUMER_KEY in original:
            raise HTTPException(409, "Original confirmation read was already issued; inspect it, do not retry")
        receipt = {"packet": packet, "request_digest": sources.digest(packet), "state": "issued", "result": None}
        updated = {**original, CONSUMER_KEY: receipt}
        claimed = await s.execute(
            update(db.BuilderConversationTurn)
            .where(db.BuilderConversationTurn.id == tid, db.BuilderConversationTurn.input == original)
            .values(input=updated)
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:
            raise HTTPException(409, "Original confirmation read changed")
        await s.commit()
    value = await rpc(packet, _token(request), op)
    validate_consumer_result(value, packet, op)
    async with db.SessionLocal() as s:
        complete = {**receipt, "state": "completed", "result": value}
        changed = await s.execute(
            update(db.BuilderConversationTurn)
            .where(db.BuilderConversationTurn.id == tid, db.BuilderConversationTurn.input == updated)
            .values(input={**original, CONSUMER_KEY: complete})
            .execution_options(synchronize_session=False)
        )
        if changed.rowcount != 1:
            raise HTTPException(409, "Original confirmation receipt changed; inspect it")
        await s.commit()
    return value


@router.get("/{sid}/turns/{tid}/confirmation-consumer")
async def inspect_confirmation(sid: str, tid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    # Reauthorize original unchanged human save before disclosing its child Run.
    expected_packet = await consumer_packet(sid, tid, request, op)
    async with db.SessionLocal() as s:
        await sessions.owned_session(s, sid, op)
        turn = await s.get(db.BuilderConversationTurn, tid)
        if turn is None or (turn.tenant_id, turn.user_id, turn.session_id) != (op.tenant, op.user, sid):
            raise HTTPException(404, "Original turn unavailable")
        receipt = deepcopy(turn.input.get(CONSUMER_KEY))
    wrapper = {
        "protocol": "builder-semantic-confirmation-consumer-read-v1",
        "session_id": sid,
        "turn_id": tid,
        "state": "not_started",
        "result": None,
        "request_issued": False,
        "retry_automatically": False,
    }
    if receipt is None:
        return wrapper
    if (
        type(receipt) is not dict
        or receipt.get("packet") != expected_packet
        or receipt.get("request_digest") != sources.digest(expected_packet)
    ):
        raise HTTPException(409, "Original confirmation read binding changed")
    wrapper.update(state="unknown", request_issued=True)
    inspect = {"protocol": "builder-semantic-managed-inspect-v1", "run_id": expected_packet["run_id"], "session_id": sid, "turn_id": tid}
    try:
        value = await rpc(inspect, _token(request), op, path="/v1/builder/semantic-managed-runs/inspect")
        validate_consumer_result(value, expected_packet, op)
        wrapper.update(state="completed", result=value)
    except (httpx.HTTPError, ValueError, HTTPException) as exc:
        if isinstance(exc, HTTPException) and exc.status_code in {401, 403}:
            raise
        # Issued but not yet admitted/observable is UNKNOWN, never not_started.
        pass
    return wrapper
