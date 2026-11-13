"""Copy a published snapshot into a new, human-confirmed Builder proposal."""
from __future__ import annotations

import hashlib
import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, field_validator
from sqlalchemy.exc import IntegrityError

from . import builder_sessions as sessions
from . import capability_catalog as catalog
from . import db
from .auth import Operator, Role, require
from .builder_contracts import DraftPayload, canonical_json, payload_digest
from .capability_catalog import CatalogRoute

router = APIRouter(prefix='/builder/sessions', route_class=CatalogRoute)


class ForkInput(sessions.StrictInput):
    request_id: str
    new_version: str = Field(min_length=1, max_length=32)
    source_digest: str = Field(pattern=r'^[a-f0-9]{64}$')

    @field_validator('request_id')
    @classmethod
    def nonce(cls, value):
        if str(UUID(value)) != value:
            raise ValueError('canonical UUID required')
        return value

    @field_validator('new_version')
    @classmethod
    def nonblank(cls, value):
        if value.strip() != value or not value.strip():
            raise ValueError('nonblank version without surrounding whitespace required')
        return value


async def authorize(request, op):
    await catalog._identity(catalog._token(request), op)


def destination(sid, nonce, op):
    return hashlib.sha256(canonical_json([op.tenant, op.user, sid, nonce, 'version-fork-v1']).encode()).hexdigest()


async def source(s, sid, op):
    row = await sessions.owned_session(s, sid, op)
    baseline = await sessions.target_baseline(s, op, row.agent_id, row.version)
    if not baseline or baseline['status'] != 'published':
        raise HTTPException(409, {'code': 'source_not_published', 'no_effect': True,
                                  'message': 'only published source versions can be copied'})
    draft = {k: baseline[k] for k in ('system_prompt', 'model_alias', 'harness', 'config')}
    return row, draft, payload_digest(draft)


async def receipt(s, sid, nonce, op):
    # Current access to the source and destination is required even for replay.
    original = await sessions.owned_session(s, sid, op)
    target = await sessions.owned_session(s, destination(sid, nonce, op), op)
    from sqlalchemy import select
    action = await s.scalar(select(db.BuilderActionRecord).where(
        db.BuilderActionRecord.session_id == target.id,
        db.BuilderActionRecord.request_id == 'version-fork-' + nonce))
    if action is None:
        raise HTTPException(404, 'fork receipt unavailable')
    try:
        intent = json.loads(action.payload['message'])
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(409, 'fork intent unavailable') from exc
    if (intent.get('source_session_id') != sid or intent.get('request_id') != nonce
            or target.agent_id != original.agent_id or intent.get('new_version') != target.version):
        raise HTTPException(409, 'fork receipt binding invalid')
    return {'protocol': 'builder-version-fork-v1', 'source_session_id': sid,
            'tenant_id': op.tenant, 'user_id': op.user, **intent,
            'session': sessions.session_view(target), 'action': sessions.action_view(action), 'replayed': True}


@router.get('/{sid}/version-forks/source')
async def read_source(sid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    await authorize(request, op)
    async with db.SessionLocal() as s:
        row, _, digest = await source(s, sid, op)
        return {'protocol': 'builder-version-fork-source-v1', 'session_id': sid,
                'tenant_id': op.tenant, 'user_id': op.user, 'agent_id': row.agent_id,
                'version': row.version, 'source_digest': digest, 'status': 'published'}


@router.get('/{sid}/version-forks/{nonce}')
async def read_fork(sid: str, nonce: UUID, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    await authorize(request, op)
    async with db.SessionLocal() as s:
        return await receipt(s, sid, str(nonce), op)


@router.post('/{sid}/version-forks')
async def fork(sid: str, body: ForkInput, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    await authorize(request, op)
    intent = {'source_session_id': sid, **body.model_dump()}
    target_id = destination(sid, body.request_id, op)
    try:
        async with db.SessionLocal() as s:
            await sessions.owned_session(s, sid, op)
            existing = await s.get(db.BuilderSession, target_id)
            if existing is not None:
                result = await receipt(s, sid, body.request_id, op)
                if any(result[k] != v for k, v in intent.items()):
                    raise HTTPException(409, 'fork request identifier already bound')
                return result
            original, draft, digest = await source(s, sid, op)
            if digest != body.source_digest:
                raise HTTPException(409, {'code': 'source_changed', 'no_effect': True, 'message': 'published source configuration changed'})
            if await sessions.target_baseline(s, op, original.agent_id, body.new_version) is not None:
                raise HTTPException(409, {'code': 'target_exists', 'no_effect': True, 'message': 'target version already exists'})
            stamp = sessions.now()
            row = db.BuilderSession(id=target_id, tenant_id=op.tenant, user_id=op.user,
                agent_id=original.agent_id, version=body.new_version, revision=1,
                pending_action_id=None, created_at=stamp, updated_at=stamp)
            s.add(row)
            await s.flush()
            proposed = await sessions.create_proposal(target_id, sessions.ProposalInput(
                request_id='version-fork-' + body.request_id, expected_revision=0,
                message=canonical_json(intent), draft=DraftPayload.model_validate(draft)), op, s)
            await s.commit()
            return {'protocol': 'builder-version-fork-v1', 'tenant_id': op.tenant,
                    'user_id': op.user, **intent, **proposed, 'replayed': False}
    except IntegrityError as exc:
        # A concurrent winner may have committed this exact immutable intent.
        async with db.SessionLocal() as s:
            result = await receipt(s, sid, body.request_id, op)
            if any(result[k] != v for k, v in intent.items()):
                raise HTTPException(409, 'fork request identifier already bound') from exc
            return result
