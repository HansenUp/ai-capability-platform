"""Current-human bridge for the one verified local standalone target profile."""
import re

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from . import builder_sessions as sessions, db
from .auth import Operator, Role, require
from .capability_catalog import CatalogRoute, _identity, _runtime_base, _token

router = APIRouter(prefix='/builder/sessions', route_class=CatalogRoute)
_transport = None


@router.get('/{sid}/model-profiles')
async def profiles(sid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    if request.query_params:
        raise HTTPException(400, 'model profile scope overrides not accepted')
    token = _token(request)
    await _identity(token, op)
    async with db.SessionLocal() as s:
        target = await sessions.owned_session(s, sid, op)
        agent, version = target.agent_id, target.version
    try:
        async with httpx.AsyncClient(timeout=30, transport=_transport, follow_redirects=False) as client:
            response = await client.get(_runtime_base() + '/v1/builder/model-profiles',
                                        headers={'Authorization': 'Bearer ' + token})
    except httpx.HTTPError as exc:
        raise HTTPException(502, 'target model verification source unavailable') from exc
    if response.status_code != 200:
        raise HTTPException(response.status_code if response.status_code in {401,403,404,409,503} else 502,
                            'target model profile unavailable for current human')
    if len(response.content) > 16384:
        raise HTTPException(502, 'model profile response too large')
    try:
        data = response.json()
    except ValueError as exc:
        raise HTTPException(502, 'model profile response invalid') from exc
    if not isinstance(data, dict) or data.get('protocol') != 'builder-model-profiles-v1' or data.get('tenant_id') != op.tenant or data.get('subject') != 'human:' + op.user:
        raise HTTPException(502, 'model profile identity binding invalid')
    metadata = data.get('metadata')
    items = data.get('profiles')
    if not isinstance(metadata, dict) or not isinstance(metadata.get('manifest_digest'), str) or re.fullmatch(r'[a-f0-9]{64}', metadata['manifest_digest']) is None:
        raise HTTPException(502, 'model profile digest invalid')
    if not isinstance(metadata.get('model_id'), str) or not 1 <= len(metadata['model_id']) <= 256 or not isinstance(metadata.get('revision'), str) or re.fullmatch(r'[a-f0-9]{40}', metadata['revision']) is None:
        raise HTTPException(502, 'model profile public identity invalid')
    if not isinstance(items, list) or len(items) > 1 or type(data.get('available')) is not bool or data['available'] != bool(items):
        raise HTTPException(502, 'model profile availability invalid')
    projected = []
    for item in items:
        expected = {'data_class': 'public', 'tools': [], 'local_generation': {
            'policy': 'locked-local-chat-v1', 'model_digest': metadata['manifest_digest']}}
        if not isinstance(item, dict) or item.get('profile_id') != 'local-standalone-generation-v1' or item.get('model_alias') != 'local-qwen' or item.get('harness') != 'mock' or item.get('config') != expected:
            raise HTTPException(502, 'unsupported target profile template')
        projected.append({k: item[k] for k in ('profile_id', 'model_alias', 'harness', 'config')})
    return {'protocol': 'builder-session-model-profiles-v1', 'session_id': sid, 'tenant_id': op.tenant,
            'user_id': op.user, 'agent_id': agent, 'version': version, 'available': data['available'],
            'metadata': {k: metadata[k] for k in ('model_id', 'revision', 'manifest_digest') if k in metadata},
            'profiles': projected, 'complete': False, 'selection_is_execution_permission': False,
            'incompatible_features': ['tools', 'RAG', 'skills', 'hooks', 'discovery', 'summaries', 'user_input', 'resource_mounts', 'model_versions']}
