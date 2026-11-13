"""Session-target adapter over the existing isolated debug attempt ledger.

Attempts remain owned by the signed human and target, not uniquely by a session.
No Runner, approval state machine or additional execution receipt is introduced.
"""
import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from . import builder_sessions as sessions
from . import db
from . import draft_debug_proxy as debug
from .auth import Operator, Role, require
from .capability_catalog import CatalogRoute

router = APIRouter(prefix="/builder/sessions", route_class=CatalogRoute)


class PrepareInput(sessions.StrictInput):
    attempt_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    text: str = Field(min_length=1, max_length=8192)
    expected_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    mock_override: bool = False
    execution_mode: Literal["mock_only", "local_real"] = "mock_only"


async def target(sid: str, op: Operator):
    async with db.SessionLocal() as s:
        row = await sessions.owned_session(s, sid, op)
        return row.agent_id, row.version


async def remember(sid: str, attempt_id: str, op: Operator):
    """Store only a navigation bookmark; Runtime remains the sole attempt ledger."""
    async with db.SessionLocal() as s:
        row = await sessions.owned_session(s, sid, op)
        row.last_debug_attempt_id = attempt_id
        await s.commit()


async def checked(sid: str, attempt_id: UUID, request: Request, op: Operator):
    agent, version = await target(sid, op)
    value = await debug.inspect(attempt_id, request, op)
    if not isinstance(value, dict) or value.get("source_agent") != agent or value.get("source_version") != version:
        raise HTTPException(404, "debug attempt unavailable for this session target")
    return value


@router.get("/{sid}/debug/source")
async def source(sid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    agent, version = await target(sid, op)
    await debug.binding(request, op)
    snapshot, digest = await debug.source(op, agent, version)
    return {"protocol": "builder-debug-source-v1", "agent_id": agent, "version": version,
            "snapshot": snapshot, "snapshot_digest": digest, "attempt_scope": "signed_human_and_target"}


@router.post("/{sid}/debug/attempts")
async def prepare(sid: str, body: PrepareInput, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    agent, version = await target(sid, op)
    value = await debug.prepare(debug.Prepare(**body.model_dump(), agent_id=agent, version=version), request, op)
    await remember(sid, body.attempt_id, op)
    return value


@router.get("/{sid}/debug/attempts")
async def active(sid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    agent, version = await target(sid, op)
    ledger = await debug.active(request, op)
    if not isinstance(ledger, dict) or ledger.get("protocol") != "isolated-draft-debug-v1":
        raise HTTPException(502, "debug ledger could not be verified")
    row = ledger.get("active")
    if row is not None and not isinstance(row, dict):
        raise HTTPException(502, "debug attempt could not be verified")
    elsewhere = bool(ledger.get("other_workbench_active")) or bool(row and (
        row.get("source_agent") != agent or row.get("source_version") != version))
    previous = None
    async with db.SessionLocal() as s:
        session = await sessions.owned_session(s, sid, op)
        bookmark = session.last_debug_attempt_id
    if bookmark and (row is None or row.get("attempt_id") != bookmark):
        try:
            previous = await checked(sid, UUID(bookmark), request, op)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
    return {"protocol": "builder-debug-active-v1", "agent_id": agent, "version": version,
            "active": None if elsewhere else row, "busy_other_target": elsewhere,
            "previous_attempt": previous,
            "attempt_scope": "signed_human_and_target"}


@router.get("/{sid}/debug/attempts/{attempt_id}")
async def inspect(sid: str, attempt_id: UUID, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    return await checked(sid, attempt_id, request, op)


@router.get("/{sid}/debug/attempts/{attempt_id}/events")
async def events(sid: str, attempt_id: UUID, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    await checked(sid, attempt_id, request, op)
    return await debug.events(attempt_id, request, op)


def evidence_invalid():
    raise HTTPException(502, 'stored Run evidence binding unavailable')


def evidence_private(value):
    forbidden = {'prompt', 'raw_prompt', 'system_prompt', 'messages', 'authorization',
                 'access_token', 'refresh_token', 'api_key', 'secret'}
    if isinstance(value, dict):
        return bool(forbidden.intersection(value)) or any(evidence_private(item) for item in value.values())
    return isinstance(value, list) and any(evidence_private(item) for item in value)


def evidence_binding(attempt, attempt_id):
    result = attempt.get('result')
    if (attempt.get('protocol') != 'isolated-draft-debug-v1' or attempt.get('attempt_id') != str(attempt_id)
            or not isinstance(result, dict) or result.get('execution_mode') != 'local_real'
            or not isinstance(result.get('run_id'), str) or not 1 <= len(result['run_id']) <= 128
            or not isinstance(attempt.get('debug_id'), str) or not 1 <= len(attempt['debug_id']) <= 128
            or not isinstance(attempt.get('snapshot_digest'), str)
            or re.fullmatch(r'[a-f0-9]{64}', attempt['snapshot_digest']) is None
            or result.get('snapshot_digest') != attempt['snapshot_digest']):
        raise HTTPException(409, 'this attempt has no bound actual Run evidence')
    if result.get('content_available') is False:
        raise HTTPException(403, 'current source authorization does not permit historical Run content')
    return {key: attempt[key] for key in ('attempt_id', 'debug_id', 'source_agent', 'source_version', 'snapshot_digest')} | {
        'run_id': result['run_id']}


@router.get('/{sid}/debug/attempts/{attempt_id}/run-evidence')
async def run_evidence(sid: str, attempt_id: UUID, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    if request.query_params:
        raise HTTPException(422, 'Run evidence does not accept caller scope or Run identifiers')
    before = evidence_binding(await checked(sid, attempt_id, request, op), attempt_id)
    token, _ = await debug.binding(request, op)
    value = await debug.proxy('/attempts/' + str(attempt_id) + '/run-evidence', token)
    try:
        if len(debug.canonical(value)) > 128 * 1024:
            evidence_invalid()
    except (ValueError, TypeError, RecursionError):
        evidence_invalid()
    if (not isinstance(value, dict) or value.get('protocol') != 'isolated-draft-run-evidence-v1'
            or any(value.get(key) != expected for key, expected in before.items())
            or type(value.get('complete')) is not bool or not isinstance(value.get('run_state'), str)
            or not 1 <= len(value['run_state']) <= 64):
        evidence_invalid()
    reference, items = value.get('rag_reference'), value.get('items')
    if not isinstance(items, list) or len(items) > 10 or (reference is None and items):
        evidence_invalid()
    if reference is not None:
        if (not isinstance(reference, dict) or not {'document_id', 'version', 'sha256', 'top_k'} <= set(reference)
                or set(reference) - {'document_id', 'version', 'sha256', 'top_k', 'search', 'generation'}
                or not isinstance(reference.get('document_id'), str) or reference.get('version') != '1'
                or not isinstance(reference.get('sha256'), str) or re.fullmatch(r'[a-f0-9]{64}', reference['sha256']) is None):
            evidence_invalid()
        try:
            if str(UUID(reference['document_id'])) != reference['document_id']:
                evidence_invalid()
        except ValueError:
            evidence_invalid()
    projected, previous_seq = [], 0
    for item in items:
        if (not isinstance(item, dict) or type(item.get('seq')) is not int or item['seq'] <= previous_seq
                or item.get('type') != 'rag.retrieved' or not isinstance(item.get('payload'), dict)
                or evidence_private(item['payload'])
                or not isinstance(item.get('ts'), str) or not 1 <= len(item['ts']) <= 64):
            evidence_invalid()
        if reference and any(item['payload'].get(key) != reference[key] for key in ('document_id', 'version', 'sha256')):
            evidence_invalid()
        projected.append({key: item[key] for key in ('seq', 'type', 'payload', 'ts')})
        previous_seq = item['seq']
    # Re-read current session/attempt authorization after the content RPC. The
    # stored attempt digest is historical; it is never replaced by current form.
    after = evidence_binding(await checked(sid, attempt_id, request, op), attempt_id)
    if after != before:
        raise HTTPException(409, 'stored attempt binding changed; read its authoritative receipt')
    projected_value = {'protocol': 'isolated-draft-run-evidence-v1', **before,
                       'session_id': sid, 'tenant_id': op.tenant, 'user_id': op.user,
                       'run_state': value['run_state'], 'rag_reference': reference, 'items': projected,
                       'complete': value['complete']}
    if len(debug.canonical(projected_value)) > 128 * 1024:
        evidence_invalid()
    return projected_value


@router.post("/{sid}/debug/attempts/{attempt_id}/execute")
async def execute(sid: str, attempt_id: UUID, body: debug.Evidence, request: Request,
                  op: Operator = Depends(require(Role.ADMIN))):
    await checked(sid, attempt_id, request, op)
    return await debug.execute(attempt_id, body, request, op)


@router.post("/{sid}/debug/attempts/{attempt_id}/acknowledge")
async def acknowledge(sid: str, attempt_id: UUID, body: debug.Evidence, request: Request,
                      op: Operator = Depends(require(Role.ADMIN))):
    await checked(sid, attempt_id, request, op)
    value = await debug.acknowledge(attempt_id, body, request, op)
    await remember(sid, str(attempt_id), op)
    return value


@router.post("/{sid}/debug/attempts/{attempt_id}/reconcile")
async def reconcile(sid: str, attempt_id: UUID, body: debug.Evidence, request: Request,
                    op: Operator = Depends(require(Role.ADMIN))):
    await checked(sid, attempt_id, request, op)
    return await debug.reconcile(attempt_id, body, request, op)
