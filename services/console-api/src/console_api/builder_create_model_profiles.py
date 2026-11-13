"""Current-human local execution templates before any Agent/session exists."""
import asyncio
import re

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from .auth import Operator, Role, require
from .capability_catalog import CatalogRoute, _identity, _runtime_base, _token

router = APIRouter(prefix='/builder/create-context', route_class=CatalogRoute)
_transport = None
WALL_SECONDS = 40
INCOMPATIBLE = ['tools', 'RAG', 'skills', 'hooks', 'discovery', 'summaries', 'user_input', 'resource_mounts', 'model_versions']


def invalid():
    raise HTTPException(502, 'Verified local model template source invalid')


def project(value, op):
    fields = {'protocol', 'tenant_id', 'subject', 'scope_id', 'available', 'metadata', 'profiles',
              'complete', 'selection_is_execution_permission'}
    if (type(value) is not dict or set(value) != fields or value['protocol'] != 'builder-model-profiles-v1'
            or value['tenant_id'] != op.tenant or value['subject'] != 'human:' + op.user
            or type(value['scope_id']) is not str or re.fullmatch('[a-f0-9]{64}', value['scope_id']) is None
            or value['complete'] is not False or value['selection_is_execution_permission'] is not False):
        invalid()
    metadata, items = value['metadata'], value['profiles']
    if (type(metadata) is not dict or set(metadata) != {'model_id', 'revision', 'manifest_digest'}
            or type(metadata['model_id']) is not str or not 1 <= len(metadata['model_id']) <= 256
            or type(metadata['revision']) is not str or re.fullmatch('[a-f0-9]{40}', metadata['revision']) is None
            or type(metadata['manifest_digest']) is not str or re.fullmatch('[a-f0-9]{64}', metadata['manifest_digest']) is None
            or type(items) is not list or len(items) > 1 or type(value['available']) is not bool
            or value['available'] != bool(items)):
        invalid()
    projected = []
    for item in items:
        expected = {'data_class': 'public', 'tools': [], 'local_generation': {
            'policy': 'locked-local-chat-v1', 'model_digest': metadata['manifest_digest']}}
        if (type(item) is not dict or set(item) != {'profile_id', 'model_alias', 'harness', 'config',
                                                  'incompatible_features', 'scope'}
                or item['profile_id'] != 'local-standalone-generation-v1' or item['model_alias'] != 'local-qwen'
                or item['harness'] != 'mock' or item['config'] != expected
                or item['incompatible_features'] != INCOMPATIBLE
                or item['scope'] != 'locked local standalone generation; not the Builder planning model'):
            invalid()
        projected.append({key: item[key] for key in ('profile_id', 'model_alias', 'harness', 'config')})
    return {'protocol': 'builder-create-model-profiles-v1', 'tenant_id': op.tenant, 'user_id': op.user,
            'available': value['available'], 'metadata': metadata, 'profiles': projected,
            'complete': False, 'selection_is_execution_permission': False, 'incompatible_features': INCOMPATIBLE}


@router.get('/model-profiles')
async def profiles(request: Request, op: Operator = Depends(require(Role.ADMIN))):
    if op.role < Role.ADMIN:
        raise HTTPException(403, 'requires ADMIN')
    if request.query_params or request.headers.get('content-length', '0') != '0' or request.headers.get('transfer-encoding'):
        raise HTTPException(400, 'Create model templates accept no caller scope or catalog')
    token = _token(request)
    try:
        async with asyncio.timeout(WALL_SECONDS):
            async with asyncio.timeout(5):
                await _identity(token, op)
            try:
                async with httpx.AsyncClient(timeout=30, transport=_transport, follow_redirects=False) as client:
                    reply = await client.get(_runtime_base() + '/v1/builder/model-profiles',
                                             headers={'Authorization': 'Bearer ' + token})
            except httpx.HTTPError as exc:
                raise HTTPException(502, 'Verified local model source unavailable; no fallback') from exc
            if reply.status_code != 200:
                raise HTTPException(reply.status_code if reply.status_code in {401, 403, 404, 409, 503} else 502,
                                    'Verified local model source refused; no fallback')
            if len(reply.content) > 16384:
                invalid()
            try:
                result = project(reply.json(), op)
            except (ValueError, TypeError, RecursionError) as exc:
                raise HTTPException(502, 'Verified local model template data invalid') from exc
            async with asyncio.timeout(5):
                await _identity(token, op)
            return result
    except TimeoutError as exc:
        raise HTTPException(503, {'code': 'BUILDER_CREATE_MODEL_PROFILES_TIMEOUT'}) from exc
