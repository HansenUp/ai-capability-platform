"""Current-human verification for changed Builder Skill refs, never a grant/lock write."""
from __future__ import annotations

import asyncio
import re
from urllib.parse import quote

from fastapi import HTTPException, Request

from . import builder_sessions, capability_catalog, db, gateway_client
from .auth import Operator, Role
from .builder_contracts import payload_digest

WALL_SECONDS = 30


def rejected():
    raise HTTPException(409, 'Skill selection or dependencies changed; refresh the current selection')


async def _source(sid, op, baseline):
    async with db.SessionLocal() as session:
        target = await builder_sessions.owned_session(session, sid, op)
        actual = await builder_sessions.target_baseline(session, op, target.agent_id, target.version)
        if payload_digest(actual) != payload_digest(baseline):
            rejected()
        return target.agent_id, target.version, target.revision, target.pending_action_id


async def _remote(method, path, token, **kwargs):
    try:
        response = await gateway_client.request(method, path, user_token=token, timeout_s=10, **kwargs)
    except gateway_client.GatewayError as exc:
        raise HTTPException(503, 'Skill verification unavailable') from exc
    if response.status_code in {401, 403}:
        raise HTTPException(response.status_code, 'Skill source denied the current user')
    if response.status_code in {404, 409}:
        rejected()
    if response.status_code != 200 or len(response.content) > 131072:
        raise HTTPException(503, 'Skill verification unavailable')
    try:
        value = response.json()
    except ValueError as exc:
        raise HTTPException(502, 'Skill verification response invalid') from exc
    if type(value) is not dict:
        raise HTTPException(502, 'Skill verification response invalid')
    return value


async def validate_change(sid: str, draft4dict: dict, baselineFull8: dict | None,
                          request: Request, op: Operator) -> None:
    """Only changed nonempty refs require current verification; caller owns final CAS/save."""
    if op.role < Role.ADMIN:
        raise HTTPException(403, 'requires ADMIN')
    config = draft4dict.get('config')
    if type(config) is not dict:
        rejected()
    old = (baselineFull8 or {}).get('config') or {}
    skills = config.get('skills')
    if payload_digest(skills) == payload_digest(old.get('skills')) or skills is None or skills == []:
        return
    inherited = old.get('skills') if type(old.get('skills')) is list else []
    if (type(skills) is not list or len(skills) > 20
            or any(type(ref) is not dict or not {'name', 'version'} <= set(ref)
                   or (set(ref) != {'name', 'version'} and not any(
                       payload_digest(ref) == payload_digest(previous) for previous in inherited))
                   or type(ref['name']) is not str or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', ref['name']) is None
                   or type(ref['version']) is not str or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.+-]{0,31}', ref['version']) is None
                   for ref in skills)
            or len({(ref['name'], ref['version']) for ref in skills}) != len(skills)):
        rejected()
    if 'synthetic_rag' in config or 'local_generation' in config:
        rejected()
    tools = config.get('tools', [])
    if type(tools) is not list or len(tools) > 500 or any(type(t) is not str or not t or len(t) > 128 for t in tools):
        rejected()
    scope = capability_catalog._discovery_scope(config) or []
    token = capability_catalog._token(request)
    try:
        async with asyncio.timeout(WALL_SECONDS):
            await capability_catalog._identity(token, op)
            source = await _source(sid, op, baselineFull8)
            agent, version, _, _ = source
            manifests = []
            for ref in skills:
                path = f"/skills/{quote(ref['name'], safe='')}/versions/{quote(ref['version'], safe='')}"
                detail = await _remote('GET', path, token)
                manifest = capability_catalog._skill_manifest(detail, ref['name'], ref['version'], op.tenant)
                if manifest is None:
                    rejected()
                for cid in manifest[0]:
                    verdict = await _remote('POST', '/authz/check', token, json={
                        'agent': agent, 'agent_version': version, 'agent_tenant': op.tenant,
                        'capability': cid, 'approved': False, 'taint': []})
                    if verdict.get('reason') == 'policy_unavailable':
                        raise HTTPException(503, 'Skill policy unavailable')
                    if verdict.get('decision') not in {'allow', 'require_approval'}:
                        rejected()
                manifests.append((path, ref, manifest))
            resolved = await _remote('POST', '/skills/resolve', token, json={
                'agent_id': agent, 'tenant': op.tenant, 'skills': [{'name': ref['name'], 'version': ref['version']} for ref in skills],
                'tools': tools, 'discovery_scope': scope})
            expected = [{'name': ref['name'], 'version': ref['version'], 'manifest_sha256': manifest[1]}
                        for _, ref, manifest in manifests]
            if resolved.get('lock') != expected or resolved.get('risk_level') not in {'read', 'write_low', 'write_high'}:
                rejected()
            for path, ref, manifest in manifests:
                current = capability_catalog._skill_manifest(await _remote('GET', path, token), ref['name'], ref['version'], op.tenant)
                if current != manifest:
                    rejected()
            await capability_catalog._identity(token, op)
            if await _source(sid, op, baselineFull8) != source:
                rejected()
    except TimeoutError as exc:
        raise HTTPException(503, 'Skill verification timed out; nothing saved') from exc
