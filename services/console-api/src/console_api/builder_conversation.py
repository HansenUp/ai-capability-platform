"""Human-scoped planning bridge; model output never grants write permission."""
import asyncio
import os
import re
from copy import deepcopy
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, model_validator
from sqlalchemy import exists, func, select, update
from sqlalchemy.exc import IntegrityError

from ai_contract.builder_context_transport import HEADER, make_context_header

from . import (
    builder_explicit_commands,
    builder_explicit_plans,
    builder_human_source_reader_v1,
    builder_managed_client,
    builder_pending_revisions,
    builder_planning_context,
    db,
)
from . import builder_sessions as sessions
from . import capability_catalog as catalog
from .auth import Operator, Role, require
from .builder_contracts import DraftPayload, canonical_json, payload_digest
from .builder_failure_diagnostics import unavailable_result
from .builder_managed_agent import descriptor
from .builder_rejection_evidence import parse_rejection_evidence

router = APIRouter(prefix="/builder", route_class=catalog.CatalogRoute)
_transport = None
MAX_SESSION_TURNS = 50
IDENTITY_WALL_SECONDS = 5


async def current_identity(token: str, op: Operator):
    """Bound this workflow's identity checks without altering shared auth RPCs."""
    try:
        async with asyncio.timeout(IDENTITY_WALL_SECONDS):
            return await catalog._identity(token, op)
    except TimeoutError as exc:
        raise HTTPException(503, 'Current identity verification timed out; read the original request, never retry automatically') from exc


def planner_rpc_timeout() -> int:
    """Explicit server budget; the model's own fixed inference limit still applies."""
    value = os.environ.get("BUILDER_PLANNER_RPC_TIMEOUT_SECONDS", "130")
    if re.fullmatch(r"[0-9]{2,3}", value) is None or not 30 <= int(value) <= 300:
        raise ValueError("invalid Builder planner RPC budget")
    return int(value)


class TurnInput(sessions.StrictInput):
    planning_mode: Literal["managed-runtime-v1"] | None = None
    request_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=2000)
    expected_revision: int = Field(ge=0)
    revise_proposal_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    revise_proposal_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def revision_pair(self):
        if self.planning_mode is not None and self.message.lstrip().startswith('/'):
            raise ValueError('explicit commands must use the explicit-command route, without managed planning mode')
        if self.planning_mode is not None and self.revise_proposal_id is not None:
            raise ValueError('managed planning requires resolving the existing proposal first')
        supplied = {'revise_proposal_id', 'revise_proposal_digest'} & self.model_fields_set
        if supplied and (self.revise_proposal_id is None or self.revise_proposal_digest is None):
            raise ValueError('omit both revision fields or provide both exact pending identifiers')
        return self


def view(turn):
    return {"id": turn.id, "request_id": turn.request_id, "state": turn.state,
            "input": turn.input, "result": turn.result, "created_at": turn.created_at.isoformat()}


async def revision_conflict(sid: str, turn_id: str, op: Operator):
    """Called only after rollback of the entire failed replacement transaction."""
    async with db.SessionLocal() as s:
        await sessions.owned_session(s, sid, op)
        turn = await s.scalar(select(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.id == turn_id, db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant, db.BuilderConversationTurn.user_id == op.user))
        if turn is None:
            raise HTTPException(404, 'Conversation turn unavailable')
        if turn.state not in {'planning', 'unknown'}:
            return {'turn': view(turn), 'replayed': True}
        result = unavailable_result(local_code='BUILDER_PENDING_PROPOSAL_CHANGED')
        stamp = datetime.now(UTC)
        claimed = await s.execute(update(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.id == turn_id, db.BuilderConversationTurn.state == turn.state
        ).values(state='failed', result=result, updated_at=stamp).execution_options(synchronize_session=False))
        await s.refresh(turn)
        await s.commit()
        return {'turn': view(turn), 'replayed': claimed.rowcount != 1}


@router.get("/sessions/{sid}/conversation")
async def history(sid: str, op: Operator = Depends(require(Role.ADMIN))):
    async with db.SessionLocal() as s:
        owner_session = await sessions.owned_session(s, sid, op)
        turns = (await s.scalars(select(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant,
            db.BuilderConversationTurn.user_id == op.user
        ).order_by(db.BuilderConversationTurn.created_at).limit(MAX_SESSION_TURNS + 1))).all()
        initial_pending = bool(owner_session.startup_request_id and not any(
            t.request_id == "start-" + owner_session.startup_request_id for t in turns))
        return {"protocol":"builder-conversation-v1", "session_id":sid,"tenant_id":op.tenant,"user_id":op.user,
                "turns": [view(t) for t in turns[:MAX_SESSION_TURNS]],
                "complete": len(turns) <= MAX_SESSION_TURNS and not initial_pending,
                "startup_pending": initial_pending,
                "max_turns": MAX_SESSION_TURNS}


@router.post("/sessions/{sid}/conversation")
async def plan(sid: str, body: TurnInput, request: Request,
               op: Operator = Depends(require(Role.ADMIN))):
    token = catalog._token(request)
    await current_identity(token, op)
    revision_source = None
    claimed_session_revision = None
    async with db.SessionLocal() as s:
        target = await sessions.owned_session(s, sid, op)
        semantic_turn = await s.scalar(select(db.BuilderConversationTurn.id).where(
            db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant,
            db.BuilderConversationTurn.user_id == op.user,
            db.BuilderConversationTurn.input["semantic_protocol"].as_string().is_not(None)))
        if semantic_turn is not None:
            raise HTTPException(409, "Use the semantic conversation controls for this session")
        # Freeze before any further await: pending-source verification refreshes
        # this ORM identity and must not move a stale request onto a newer turn.
        observed_session_revision = target.revision
        if target.startup_request_id:
            initial_request = "start-" + target.startup_request_id
            if body.request_id == initial_request:
                if body.message != target.startup_message or body.expected_revision != 0:
                    raise HTTPException(409, "initial request is bound to the stored startup intent")
            else:
                initial_turn = await s.scalar(select(db.BuilderConversationTurn.id).where(
                    db.BuilderConversationTurn.session_id == sid,
                    db.BuilderConversationTurn.request_id == initial_request))
                if initial_turn is None:
                    raise HTTPException(409, "initial planning unresolved; read or cancel the original start request")
        # Omitting the new mode keeps historical request fingerprints identical.
        intent = body.model_dump(exclude_none=True)
        digest = payload_digest(intent)
        existing = await s.scalar(select(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.request_id == body.request_id))
        if existing:
            if existing.input_digest != digest:
                raise HTTPException(409, "request identifier already bound")
            return {"turn": view(existing), "replayed": True}
        count = await s.scalar(select(func.count()).select_from(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.session_id == sid))
        if count >= MAX_SESSION_TURNS:
            raise HTTPException(409, "session planning budget exhausted; open a new session for the same target")
        active = await s.scalar(select(db.BuilderConversationTurn.id).where(
            db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.state.in_(["planning", "unknown"])))
        if active:
            raise HTTPException(409, "planning result unresolved; read persisted turn")
        baseline = await sessions.target_baseline(s, op, target.agent_id, target.version)
        if (baseline["revision"] if baseline else 0) != body.expected_revision:
            raise HTTPException(409, "draft changed; reload before planning")
        if body.revise_proposal_id is not None:
            revision_source = await builder_pending_revisions.prepare_pending_revision(
                s, sid, op, action_id=body.revise_proposal_id,
                action_digest=body.revise_proposal_digest, expected_revision=body.expected_revision)
        elif target.pending_action_id:
            raise HTTPException(409, "resolve pending proposal first")
        claimed_session_revision = observed_session_revision + 1
        claimed = await s.execute(update(db.BuilderSession).where(
            db.BuilderSession.id == sid, db.BuilderSession.revision == observed_session_revision
        ).values(revision=claimed_session_revision).execution_options(synchronize_session=False))
        if claimed.rowcount != 1:
            raise HTTPException(409, "session changed; reload")
        previous = (await s.scalars(select(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.state == "completed"
        ).order_by(db.BuilderConversationTurn.created_at.desc()).limit(4))).all()
        messages = []
        for prior in reversed(previous):
            # The current baseline is authoritative. Repeating historical full
            # snapshots exceeds Message's budget and can revive cancelled edits.
            decision = prior.result.get("decision")
            answer = (prior.result.get("question") if decision == "clarify" else None)
            if not isinstance(answer, str):
                answer = f"decision: {decision}; previous proposal is historical, current baseline is authoritative."
            messages.extend([{"role": "user", "content": prior.input["message"]},
                             {"role": "assistant", "content": answer}])
        stamp = datetime.now(UTC)
        turn = db.BuilderConversationTurn(id=uuid4().hex, session_id=sid, tenant_id=op.tenant,
            user_id=op.user, request_id=body.request_id,
            input={**intent, "baseline": baseline, "managed_agent": descriptor(),
                   "source_scope": builder_human_source_reader_v1.source_scope_for_creation(
                       target, baseline, claimed_session_revision=claimed_session_revision),
                   **({'proposal_basis': {**revision_source.metadata(),
                                          'claimed_session_revision': claimed_session_revision}}
                      if revision_source is not None else {})}, input_digest=digest,
            state="planning", result=None, created_at=stamp, updated_at=stamp)
        s.add(turn)
        await s.commit()
        turn_id = turn.id
    reply = None
    planner_request = None
    explicit_command = None
    try:
        explicit_command = builder_explicit_commands.parse_command(body.message)
        if explicit_command is not None:
            command_baseline = (revision_source.draft if revision_source is not None else
                                {key: baseline[key] for key in ('system_prompt', 'model_alias', 'harness', 'config')}
                                if baseline else None)
            source_metadata = {
                'source_kind': ('pending_proposal' if revision_source is not None else
                                'new_draft' if baseline is None else 'agent_baseline'),
                'agent_baseline_is_none': baseline is None,
                'pending_action_id': revision_source.basis.action_id if revision_source is not None else None,
                'pending_action_digest': revision_source.basis.action_digest if revision_source is not None else None,
                'agent_baseline_digest': payload_digest(baseline),
            }
            draft, evidence = await builder_explicit_plans.compile_explicit(
                explicit_command, sid, request, op, command_baseline, source_metadata)
            if (evidence.get('protocol') != 'builder-explicit-user-command-v1'
                    or evidence.get('origin') != 'explicit_user_command'
                    or evidence.get('model_call_scope') != 'planning_llm'
                    or evidence.get('tenant_id') != op.tenant or evidence.get('subject') != 'human:' + op.user
                    or evidence.get('session_id') != sid or evidence.get('agent_id') != target.agent_id
                    or evidence.get('version') != target.version
                    or any(evidence.get(key) is not False for key in (
                        'native_model_called', 'planning_model_called', 'fresh_inference', 'native_schema_sampling',
                        'postprocessing_repair', 'executes_actions'))
                    or evidence.get('draft_digest') != payload_digest(draft.model_dump(mode='json'))
                    or any(key in evidence for key in ('model_intent', 'model_operations', 'model_manifest_digest'))):
                raise ValueError('explicit command evidence does not match its actual non-model source')
            async with db.SessionLocal() as s:
                await sessions.owned_session(s, sid, op)
                frozen = await s.get(db.BuilderConversationTurn, turn_id)
                if frozen.state != 'planning':
                    return {'turn': view(frozen), 'replayed': True}
                frozen.input = {**frozen.input, 'explicit_command_plan': evidence}
                await s.commit()
            result = {'protocol': 'builder-plan-v1', 'decision': 'propose', 'question': None,
                      'draft': draft.model_dump(mode='json'), 'evidence': evidence}
            state = 'completed'
        elif body.planning_mode == 'managed-runtime-v1':
            planner_request = {"message": body.message, "history": messages,
                "baseline": {k: baseline[k] for k in ("system_prompt", "model_alias", "harness", "config")} if baseline else None,
                "capabilities": None}
            result = await builder_managed_client.plan(sid, turn_id, planner_request, baseline, token, op)
            state = "completed"
        else:
            # The existing general catalog query has a separate 1000-character
            # budget. RAG document selection must see the whole user message.
            rag_options = {'rag_query': body.message} if os.getenv('BUILDER_PLANNING_RAG_CONTEXT', '0') == '1' else {}
            context = await builder_planning_context.build_context(sid, body.message[:1000], request, op, **rag_options)
            if context["baseline_digest"] != payload_digest(baseline):
                raise ValueError("draft changed before planning context was frozen")
            planner_request = {"message": body.message, "history": messages,
                "baseline": (revision_source.draft if revision_source is not None else
                             {k: baseline[k] for k in ("system_prompt", "model_alias", "harness", "config")}
                             if baseline else None),
                "capabilities": context["capabilities"]}
            async with db.SessionLocal() as s:
                await sessions.owned_session(s, sid, op)
                frozen = await s.get(db.BuilderConversationTurn, turn_id)
                if frozen.state != "planning":
                    return {"turn": view(frozen), "replayed": True}
                frozen.input = {**frozen.input, "planner_input": planner_request,
                                "planning_context_failures": context["failures"]}
                await s.commit()
            budget = planner_rpc_timeout()
            # httpx phase deadlines reset on each body chunk; the whole RPC must not.
            async with asyncio.timeout(budget):
                async with httpx.AsyncClient(timeout=budget, transport=_transport, follow_redirects=False) as client:
                    reply = await client.post(catalog._runtime_base() + "/v1/builder/plan",
                        headers={"Authorization": "Bearer " + token,
                                 HEADER: make_context_header(planner_request, tenant=op.tenant,
                                     subject="human:" + op.user, session_id=sid)},
                        json=planner_request)
            if reply.status_code != 200:
                raise ValueError("planner unavailable or refused")
            if len(reply.content) > 65536:
                raise ValueError("planner response too large")
            result = reply.json()
            if not isinstance(result, dict) or result.get("protocol") != "builder-plan-v1":
                raise ValueError("invalid planner protocol")
            evidence = result.get("evidence")
            if (not isinstance(evidence, dict) or evidence.get("tenant_id") != op.tenant
                    or evidence.get("subject") != "human:" + op.user
                    or not isinstance(evidence.get("scope_id"), str)
                    or re.fullmatch(r"[a-f0-9]{64}", evidence["scope_id"]) is None
                    or evidence.get("input_digest") != payload_digest(planner_request)
                    or evidence.get("fresh_inference") is not True
                    or evidence.get("executes_actions") is not False
                    or evidence.get("postprocessing_repair") is not False):
                raise ValueError("planner evidence not bound to this human and frozen request")
            if evidence.get("context_origin") != "console_signed_snapshot" or evidence.get("context_session_id") != sid:
                raise ValueError("planner did not verify this session's observation source")
            decision = result.get("decision")
            if decision not in {"propose", "clarify", "refuse"}:
                raise ValueError("invalid planner decision")
            if decision == "propose":
                if result.get("question") is not None:
                    raise ValueError("proposal cannot contain a clarification")
                DraftPayload.model_validate(result.get("draft"))
            elif result.get("draft") is not None or (decision == "clarify" and
                    (not isinstance(result.get("question"), str) or not result["question"].strip())):
                raise ValueError("invalid clarification/refusal")
            elif decision == "refuse" and result.get("question") is not None:
                raise ValueError("refusal cannot contain a clarification")
            state = "completed"
    except (ValueError, httpx.HTTPError, HTTPException, TimeoutError) as exc:
        local_code = 'BUILDER_PLANNER_TIMEOUT' if isinstance(exc, TimeoutError) else None
        if isinstance(exc, builder_managed_client.ManagedTerminalFailure):
            local_code = 'BUILDER_MANAGED_LOOP_FAILED'
        if (isinstance(exc, HTTPException) and isinstance(exc.detail, dict)
                and isinstance(exc.detail.get('code'), str)
                and exc.detail.get('code') in {'BUILDER_CONTEXT_TIMEOUT', 'BUILDER_RAG_DOCUMENT_AMBIGUOUS',
                    'BUILDER_PENDING_PROPOSAL_CHANGED', 'BUILDER_EXPLICIT_TEMPLATE_UNAVAILABLE'}):
            local_code = exc.detail['code']
        if isinstance(exc, builder_explicit_commands.ExplicitCommandError) and exc.code in {
                'BUILDER_EXPLICIT_COMMAND_INVALID', 'BUILDER_EXPLICIT_TEMPLATE_UNAVAILABLE'}:
            local_code = exc.code
        result = unavailable_result(reply, local_code=local_code)
        if planner_request is not None:
            rejected = parse_rejection_evidence(reply, input_digest=payload_digest(planner_request), tenant=op.tenant,
                subject='human:' + op.user, session_id=sid, code=result['failure_code'])
            if rejected is not None:
                result['rejection_evidence'] = rejected
        state = ("unknown" if body.planning_mode is not None
                 and not isinstance(exc, builder_managed_client.ManagedTerminalFailure) else "failed")
    return await finalize(sid, turn_id, body, token, op, result, state, revision_source,
                          claimed_session_revision, explicit_command)


async def finalize(sid, turn_id, body, token, op, result, state, revision_source=None,
                   claimed_session_revision=None, explicit_command=None, source_basis=None):
    await current_identity(token, op)
    async with db.SessionLocal() as s:
        owner = await sessions.owned_session(s, sid, op)
        turn = await s.get(db.BuilderConversationTurn, turn_id)
        source_conditions = []
        if source_basis is not None:
            from .builder_multiturn_confirm_v1 import _json_condition
            current_source = {'input': turn.input, 'input_digest': turn.input_digest,
                              'result': turn.result, 'state': turn.state,
                              'session_revision': owner.revision, 'agent_id': owner.agent_id,
                              'version': owner.version, 'pending_action_id': owner.pending_action_id}
            if canonical_json(current_source) != canonical_json(source_basis):
                raise HTTPException(409, 'Original collection source changed; read the same request')
            source_conditions = [db.BuilderConversationTurn.input == source_basis['input'],
                db.BuilderConversationTurn.input_digest == source_basis['input_digest'],
                _json_condition(db.BuilderConversationTurn.result, source_basis['result']),
                exists(select(db.BuilderSession.id).where(db.BuilderSession.id == sid,
                    db.BuilderSession.tenant_id == op.tenant, db.BuilderSession.user_id == op.user,
                    db.BuilderSession.revision == source_basis['session_revision'],
                    db.BuilderSession.agent_id == source_basis['agent_id'],
                    db.BuilderSession.version == source_basis['version'],
                    db.BuilderSession.pending_action_id == source_basis['pending_action_id']))]
        if turn.state not in {"planning", "unknown"}:
            return {"turn": view(turn), "replayed": True}
        claimed = await s.execute(update(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.id == turn_id,
            db.BuilderConversationTurn.state == turn.state, *source_conditions
        ).values(state="completing").execution_options(synchronize_session=False))
        if claimed.rowcount != 1:
            raise HTTPException(409, "turn changed; read persisted result")
        if state == "completed" and result["decision"] == "propose":
            if revision_source is not None:
                try:
                    proposal = await builder_pending_revisions.replace_pending_revision(
                        s, sid, op, basis=revision_source, expected_session_revision=claimed_session_revision,
                        request_id="conversation-" + turn_id, message=body.message,
                        draft=DraftPayload.model_validate(result['draft']))
                except (HTTPException, IntegrityError) as exc:
                    # No savepoint: SQLite must roll back old-action cancellation,
                    # pointer changes, replacement and completing claim together.
                    await s.rollback()
                    if isinstance(exc, HTTPException) and exc.status_code != 409:
                        raise
                    return await revision_conflict(sid, turn_id, op)
            else:
                try:
                    proposal = await sessions.create_proposal(sid, sessions.ProposalInput(
                        request_id="conversation-" + turn_id, expected_revision=body.expected_revision,
                        message=body.message, draft=DraftPayload.model_validate(result["draft"])), op, s)
                except (HTTPException, IntegrityError) as exc:
                    if explicit_command is None and body.planning_mode is None:
                        raise
                    await s.rollback()
                    if isinstance(exc, HTTPException) and exc.status_code != 409:
                        raise
                    return await revision_conflict(sid, turn_id, op)
            if (turn.input.get('managed_run') or {}).get('agent_version') in {
                'managed-builder-v22', 'managed-builder-v24', 'managed-builder-v25'
            }:
                if turn.input['managed_run']['agent_version'] == 'managed-builder-v25':
                    from .builder_multiturn_v25_service import bind_action_payload
                elif turn.input['managed_run']['agent_version'] == 'managed-builder-v24':
                    from .builder_multiturn_v24_service import bind_action_payload
                else:
                    from .builder_multiturn_confirm_v1 import bind_action_payload
                original_action = await s.get(db.BuilderActionRecord, proposal['action']['id'])
                original_action.payload = bind_action_payload(original_action.payload, turn.input.get('managed_proposal_witness'))
                original_action.payload_digest = payload_digest(original_action.payload)
                await s.flush()
            result = {**result, "proposal_action_id": proposal["action"]["id"]}
        turn.state, turn.result, turn.updated_at = state, result, datetime.now(UTC)
        await s.commit()
        return {"turn": view(turn), "replayed": False}


@router.post("/sessions/{sid}/conversation/{tid}/cancel")
async def cancel_turn(sid: str, tid: str, op: Operator = Depends(require(Role.ADMIN)), request: Request = None):
    async with db.SessionLocal() as s:
        await sessions.owned_session(s, sid, op)
        turn = await s.scalar(select(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.id == tid, db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant, db.BuilderConversationTurn.user_id == op.user))
        if turn is not None and turn.input.get("semantic_protocol"):
            raise HTTPException(409, "Use the semantic logical cancellation controls")
        binding = turn.input.get('managed_run') if turn else None
        token = catalog._token(request) if binding and request is not None else None
        if binding and token is None:
            raise HTTPException(401, 'Current terminal identity is required to cancel a managed Run')
        if binding:
            await current_identity(token, op)
        changed = await s.execute(update(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.id == tid, db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant, db.BuilderConversationTurn.user_id == op.user,
            db.BuilderConversationTurn.state.in_(["planning", "unknown"])
        ).values(state="cancelled", updated_at=datetime.now(UTC)))
        if changed.rowcount != 1:
            raise HTTPException(409, "turn cannot be cancelled; read result")
        await s.commit()
    physically_stopped = False
    if binding:
        try:
            receipt = await builder_managed_client.control('cancel', sid, tid, binding, token, op)
            physically_stopped = receipt.get('inference_physically_stopped') is True
        except (ValueError, httpx.HTTPError, TimeoutError):
            pass  # The durable Console cancellation already rejects every late candidate.
    return {"state": "cancelled", "inference_physically_stopped": physically_stopped}


@router.post("/sessions/{sid}/conversation/{tid}/collect")
async def collect_turn(sid: str, tid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    """Explicitly collect a completed original Run; never drive or repeat inference."""
    token = catalog._token(request)
    await current_identity(token, op)
    async with db.SessionLocal() as s:
        owner = await sessions.owned_session(s, sid, op)
        turn = await s.scalar(select(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.id == tid, db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant, db.BuilderConversationTurn.user_id == op.user))
        if turn is None:
            raise HTTPException(404, 'Conversation turn unavailable')
        if turn.state not in {'planning', 'unknown'}:
            return {'turn': view(turn), 'replayed': True}
        binding = turn.input.get('managed_run')
        planner_input = turn.input.get('planner_input')
        if not binding or not planner_input:
            raise HTTPException(409, 'No original managed Run is bound')
        body = TurnInput.model_validate({key: turn.input[key] for key in TurnInput.model_fields if key in turn.input})
        source_basis = deepcopy({'input': turn.input, 'input_digest': turn.input_digest,
            'result': turn.result, 'state': turn.state, 'session_revision': owner.revision,
            'agent_id': owner.agent_id, 'version': owner.version, 'pending_action_id': owner.pending_action_id})
    try:
        value = await builder_managed_client.control('inspect', sid, tid, binding, token, op)
        agent_version, planning_policy = builder_managed_client.bound_profile(binding)
        result = builder_managed_client.validate_result(value, sid, tid, binding['run_id'],
            binding['definition_digest'], planner_input, op, agent_version=agent_version, planning_policy=planning_policy,
            resource_pins=builder_managed_client.bound_resource(binding),
            native_pins=builder_managed_client.bound_native(binding))
    except (ValueError, httpx.HTTPError, TimeoutError) as exc:
        raise HTTPException(409, 'Original Run has no verified completed result; no inference was repeated') from exc
    return await finalize(sid, tid, body, token, op, result, 'completed', source_basis=source_basis)
