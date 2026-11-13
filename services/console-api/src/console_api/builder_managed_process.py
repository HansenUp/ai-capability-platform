"""Read only projections of the original owned Turn and actual Runtime Run."""
from __future__ import annotations

import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import select

from . import builder_conversation as conversation
from . import builder_conversation_start as starts
from . import builder_managed_client as client
from . import builder_sessions as sessions
from . import db
from .auth import Operator, Role, require
from .builder_contracts import payload_digest
from .capability_catalog import CatalogRoute, _token

router = APIRouter(prefix='/builder', route_class=CatalogRoute)


def native_source_digest(target, turn):
    """Canonical typed JSON freezes source values, not mutable ORM identities."""
    try:
        data = turn.input
        binding = data.get('managed_run') if type(data) is dict else None
        planner = data.get('planner_input') if type(data) is dict else None
        if (type(binding) is not dict or type(planner) is not dict
                or binding.get('agent_version') not in {'managed-builder-v14', 'managed-builder-v15', 'managed-builder-v16', 'managed-builder-v17', 'managed-builder-v18', 'managed-builder-v19', 'managed-builder-v20', 'managed-builder-v21', 'managed-builder-v22', 'managed-builder-v24', 'managed-builder-v25'}
                or binding.get('planner_input_digest') != payload_digest(planner)):
            raise ValueError
        client.bound_profile(binding)
        client.bound_resource(binding)
        client.bound_native(binding)
        return payload_digest({'target': {'agent_id': target.agent_id, 'version': target.version,
            'revision': target.revision, 'pending_action_id': target.pending_action_id},
            'turn': {'id': turn.id, 'request_id': turn.request_id, 'state': turn.state,
                     'input_digest': turn.input_digest, 'input': data, 'result': turn.result}})
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(503, 'Managed native event source changed') from None


async def project(sid, request_id, request, op, since_seq, *, startup_request_id=None):
    token = _token(request)
    await conversation.current_identity(token, op)
    async with db.SessionLocal() as s:
        target = await sessions.owned_session(s, sid, op)
        turn = await s.scalar(select(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.session_id == sid, db.BuilderConversationTurn.request_id == request_id,
            db.BuilderConversationTurn.tenant_id == op.tenant, db.BuilderConversationTurn.user_id == op.user))
        binding = turn.input.get('managed_run') if turn else None
        native_source = (native_source_digest(target, turn)
                         if type(binding) is dict
                         and binding.get('agent_version') in {'managed-builder-v14', 'managed-builder-v15', 'managed-builder-v16', 'managed-builder-v17', 'managed-builder-v18', 'managed-builder-v19', 'managed-builder-v20', 'managed-builder-v21', 'managed-builder-v22', 'managed-builder-v24', 'managed-builder-v25'}
                         else None)
        scope = {'tenant_id': op.tenant, 'user_id': op.user, 'session_id': sid,
                 'request_id': startup_request_id or request_id, 'turn_request_id': turn.request_id if turn else None,
                 'turn_id': turn.id if turn else None, 'agent_id': target.agent_id, 'version': target.version,
                 'startup_request_id': startup_request_id}
        state = turn.state if turn else None
        result = turn.result if turn else None
        tid = turn.id if turn else None
    value = None
    if binding:
        try:
            value = await client.control('inspect', sid, tid, binding, token, op)
        except (ValueError, TimeoutError, client.httpx.HTTPError):
            value = None
    await conversation.current_identity(token, op)
    async with db.SessionLocal() as s:
        await sessions.owned_session(s, sid, op)
        if native_source is not None:
            # One fresh joined SQL observation after the last authorization await.
            # No later await may return a projection of an earlier Turn/binding.
            current = (await s.execute(select(
                db.BuilderSession.agent_id, db.BuilderSession.version, db.BuilderSession.revision,
                db.BuilderSession.pending_action_id, db.BuilderConversationTurn.id,
                db.BuilderConversationTurn.request_id, db.BuilderConversationTurn.state,
                db.BuilderConversationTurn.input_digest, db.BuilderConversationTurn.input,
                db.BuilderConversationTurn.result,
            ).join(db.BuilderConversationTurn, db.BuilderConversationTurn.session_id == db.BuilderSession.id).where(
                db.BuilderSession.id == sid, db.BuilderSession.tenant_id == op.tenant, db.BuilderSession.user_id == op.user,
                db.BuilderConversationTurn.id == tid, db.BuilderConversationTurn.request_id == request_id,
                db.BuilderConversationTurn.tenant_id == op.tenant, db.BuilderConversationTurn.user_id == op.user))).one_or_none()
            if current is None or native_source_digest(current, current) != native_source:
                raise HTTPException(503, 'Managed native event source changed')
    terminal = state in {'completed', 'failed', 'cancelled'}
    phase = ('terminal' if terminal else 'unknown' if state == 'unknown' or (binding and value is None)
             else 'running' if binding else 'registered' if turn else 'registering')
    items = value.get('items', []) if value else []
    event_keys = {'seq', 'type', 'call_id', 'tool_name', 'status', 'summary', 'event_payload_digest'}
    if (not isinstance(items, list) or len(items) > 256 or any(
            type(item) is not dict or set(item) != event_keys or type(item.get('seq')) is not int
            or type(item.get('event_payload_digest')) is not str
            or re.fullmatch('[a-f0-9]{64}', item['event_payload_digest']) is None for item in items)):
        raise HTTPException(503, 'Managed event projection unavailable')
    items = [item for item in items if type(item) is dict and type(item.get('seq')) is int and item['seq'] > since_seq]
    managed_run = value.get('managed_run') if value else None
    if value and (value.get('run_id') != binding['run_id'] or value.get('session_id') != sid or value.get('turn_id') != tid):
        raise HTTPException(503, 'Managed event scope invalid')
    if value:
        metadata = value.get('metadata')
        if (type(metadata) is not dict or metadata.get('tenant_id') != op.tenant
                or metadata.get('subject') != 'human:' + op.user
                or metadata.get('definition_digest') != binding['definition_digest']
                or (metadata.get('agent_version'), metadata.get('planning_policy')) != client.bound_profile(binding)):
            raise HTTPException(503, 'Managed event identity invalid')
        if binding.get('agent_version') in {'managed-builder-v14', 'managed-builder-v15', 'managed-builder-v16', 'managed-builder-v17', 'managed-builder-v18', 'managed-builder-v19', 'managed-builder-v20', 'managed-builder-v21', 'managed-builder-v22', 'managed-builder-v24', 'managed-builder-v25'}:
            pins = (client.bound_resource(binding) or {}) | (client.bound_native(binding) or {})
            if (metadata.get('input_digest') != binding.get('planner_input_digest')
                    or any(metadata.get(key) != expected for key, expected in pins.items())):
                raise HTTPException(503, 'Managed native event source pins invalid')
    if items and managed_run is None:
        raise HTTPException(503, 'Managed events have no bound Run')
    if managed_run is not None:
        run_keys = {'run_id', 'agent_id', 'version', 'definition_digest', 'state', 'last_seq'}
        if (type(managed_run) is not dict or set(managed_run) != run_keys
                or managed_run.get('run_id') != binding['run_id']
                or managed_run.get('definition_digest') != binding['definition_digest']
                or type(managed_run.get('last_seq')) is not int or managed_run['last_seq'] < 0
                or managed_run.get('state') not in {'submitted', 'working', 'completed', 'failed', 'canceled'}):
            raise HTTPException(503, 'Managed Run projection unavailable')
        if (binding.get('agent_version') in {'managed-builder-v14', 'managed-builder-v15', 'managed-builder-v16', 'managed-builder-v17', 'managed-builder-v18', 'managed-builder-v19', 'managed-builder-v20', 'managed-builder-v21', 'managed-builder-v22', 'managed-builder-v24', 'managed-builder-v25'}
                and managed_run.get('version') != binding['agent_version']):
            raise HTTPException(503, 'Managed native event version invalid')
    outcome = None
    if terminal and result:
        outcome = {'decision': result.get('decision', 'unavailable'), 'question': result.get('question'),
                   'proposal_action_id': result.get('proposal_action_id')}
    return {'protocol': 'builder-managed-process-v1', 'scope': scope, 'phase': phase,
            'turn_state': state, 'managed_run': managed_run, 'items': items,
            'next_seq': max([since_seq, *(item['seq'] for item in items)]), 'complete': terminal, 'outcome': outcome}


@router.get('/sessions/{sid}/conversation/by-request/{request_id}/managed-events')
async def events(sid: str, request_id: str, request: Request, response: Response,
                 since_seq: int = Query(default=0, ge=0), op: Operator = Depends(require(Role.ADMIN))):
    response.headers['Cache-Control'] = 'no-store'
    return await project(sid, request_id, request, op, since_seq)


@router.get('/conversation-starts/{request_id}/managed-events')
async def startup_events(request_id: UUID, request: Request, response: Response,
                         since_seq: int = Query(default=0, ge=0), op: Operator = Depends(require(Role.ADMIN))):
    response.headers['Cache-Control'] = 'no-store'
    sid = starts.session_id(request_id, op)
    async with db.SessionLocal() as s:
        row = await s.get(db.BuilderSession, sid)
        if row is None:
            await conversation.current_identity(_token(request), op)
            return {'protocol': 'builder-managed-process-v1', 'scope': {
                'tenant_id': op.tenant, 'user_id': op.user, 'session_id': None, 'request_id': str(request_id),
                'turn_request_id': None, 'turn_id': None, 'agent_id': None, 'version': None,
                'startup_request_id': str(request_id)}, 'phase': 'registering', 'turn_state': None,
                'managed_run': None, 'items': [], 'next_seq': since_seq, 'complete': False, 'outcome': None}
        if row.startup_request_id != str(request_id):
            raise HTTPException(409, 'Startup binding changed')
    return await project(sid, 'start-' + str(request_id), request, op, since_seq, startup_request_id=str(request_id))
