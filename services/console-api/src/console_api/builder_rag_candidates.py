"""Independent current-human RAG candidates; deliberately not wired into v4."""
import asyncio
import hashlib
import json
import re
from copy import deepcopy

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from . import builder_rag_profiles as profiles
from . import builder_sessions as sessions
from . import db
from .auth import Operator, Role, require
from .capability_catalog import CatalogRoute, _runtime_base

router = APIRouter(prefix='/builder/sessions', route_class=CatalogRoute)
_transport = None
WALL_SECONDS = 30
MODES = {'keyword', 'neural_generation'}
PROFILE_IDS = {'keyword': 'local-synthetic-keyword-v1', 'neural_generation': 'local-neural-generation-v1'}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def invalid():
    raise HTTPException(502, 'Current RAG candidate response cannot be verified')


def sha(value):
    return type(value) is str and re.fullmatch(r'[a-f0-9]{64}', value) is not None


def _ambiguous_source(reply):
    if reply.status_code != 409 or len(reply.content) > 512:
        return False
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate source error field')
            result[key] = value
        return result
    try:
        value = json.loads(reply.content, object_pairs_hook=unique)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return False
    return value == {'detail': {'code': 'RAG_CANDIDATES_AMBIGUOUS'}}


def metadata(value):
    projected = profiles.metadata(value)
    if projected['parser_version'] != 'synthetic-txt-char512-overlap64-v1' or canonical(projected) != canonical(value):
        invalid()  # Do not silently change the full-profile digest by projection.
    return projected


def project_profile(value, document):
    if type(value) is not dict or set(value) != {'profile_id', 'mode', 'document', 'model_alias', 'harness', 'config'}:
        invalid()
    mode = value['mode']
    if (type(mode) is not str or mode not in MODES or value['profile_id'] != PROFILE_IDS[mode]
            or value['model_alias'] != 'default-chat' or value['harness'] != 'mock'
            or metadata(value['document']) != document):
        invalid()
    config = value['config']
    if (type(config) is not dict or set(config) != {'data_class', 'tools', 'synthetic_rag'}
            or config['data_class'] != 'public' or config['tools'] != []):
        invalid()
    reference = config['synthetic_rag']
    fields = {'document_id', 'version', 'sha256', 'top_k'}
    if (type(reference) is not dict or set(reference) != (fields if mode == 'keyword' else fields | {'search', 'generation'})
            or any(reference.get(key) != document[key] for key in ('document_id', 'version', 'sha256'))
            or type(reference['top_k']) is not int or reference['top_k'] != 3):
        invalid()
    if mode == 'neural_generation':
        search, generation = reference['search'], reference['generation']
        if (type(search) is not dict or set(search) != {'mode', 'vector_index_digest', 'rerank', 'neural'}
                or search['mode'] != 'hybrid' or search['rerank'] is not True
                or type(generation) is not dict or set(generation) != {'model_digest', 'evaluation'}):
            invalid()
        neural, evaluation = search['neural'], generation['evaluation']
        if (type(neural) is not dict or set(neural) != {'embedding_digest', 'reranker_digest'}
                or type(evaluation) is not dict or set(evaluation) != {'model_digest', 'policy_version'}
                or evaluation['policy_version'] != 'cited-claims-nli-v1'):
            invalid()
        if not all(sha(pin) for pin in [search['vector_index_digest'], *neural.values(),
                                      generation['model_digest'], evaluation['model_digest']]):
            invalid()
        if (document.get('neural_index_digest') != search['vector_index_digest']
                or document.get('embedding_manifest_digest') != neural['embedding_digest']
                or document.get('reranker_manifest_digest') != neural['reranker_digest']):
            invalid()
    return value


def project(value, op):
    expected = {'protocol', 'document', 'items', 'unavailable', 'complete', 'selection_is_authorization', 'evidence'}
    if (type(value) is not dict or set(value) != expected or value['protocol'] != 'builder-rag-candidate-profiles-v1'
            or value['complete'] is not False or value['selection_is_authorization'] is not False):
        invalid()
    evidence = value['evidence']
    if (type(evidence) is not dict or set(evidence) != {'scope_id', 'tenant_id', 'subject', 'checks',
            'local_synthetic_only', 'executes_actions', 'context_is_authorization'}
            or not sha(evidence['scope_id']) or evidence['tenant_id'] != op.tenant
            or evidence['subject'] != 'human:' + op.user or evidence['checks'] != {}
            or evidence['local_synthetic_only'] is not True or evidence['executes_actions'] is not False
            or evidence['context_is_authorization'] is not False):
        invalid()
    items, unavailable = value['items'], value['unavailable']
    if type(items) is not list or len(items) > 2 or type(unavailable) is not list or len(unavailable) > 2:
        invalid()
    document = None if value['document'] is None else metadata(value['document'])
    modes, refs, projected = set(), set(), []
    for item in items:
        if type(item) is not dict or set(item) != {'profile_ref', 'profile'} or document is None or not sha(item['profile_ref']):
            invalid()
        profile = project_profile(item['profile'], document)
        digest = hashlib.sha256(canonical(profile).encode()).hexdigest()
        if digest != item['profile_ref'] or digest in refs or profile['mode'] in modes:
            invalid()
        refs.add(digest)
        modes.add(profile['mode'])
        projected.append({'profile_ref': digest, 'profile': profile})
    for absent in unavailable:
        if (type(absent) is not dict or set(absent) != {'mode', 'code'} or type(absent['mode']) is not str
                or absent['mode'] not in MODES or absent['mode'] in modes
                or absent['code'] != ('RAG_DOCUMENT_UNAVAILABLE' if document is None else 'RAG_TEMPLATE_UNAVAILABLE')):
            invalid()
        modes.add(absent['mode'])
    if modes != MODES:
        invalid()
    if len(canonical(projected).encode()) > 6144:
        raise HTTPException(503, {'code': 'RAG_CANDIDATES_EXCEEDED'})
    return {'document': document, 'items': projected, 'unavailable': unavailable}


def planning_observation(value, *, sid: str, agent: str, version: str, op: Operator):
    """Pure v5 projection of a just-read, server-owned envelope; no permission grant.

    Callers must obtain value through build_candidates for this request. This
    helper does not accept client catalogs or turn a failed source into empty
    success. Existing v4 planning-context is deliberately unchanged.
    """
    fields = {'protocol', 'session_id', 'tenant_id', 'user_id', 'agent_id', 'version',
              'document', 'items', 'unavailable', 'available', 'complete', 'selection_is_authorization'}
    if op.role < Role.ADMIN:
        raise HTTPException(403, 'requires ADMIN')
    if (type(value) is not dict or set(value) != fields
            or value['protocol'] != 'builder-session-rag-candidate-profiles-v1'
            or (value['session_id'], value['tenant_id'], value['user_id'], value['agent_id'], value['version'])
            != (sid, op.tenant, op.user, agent, version)
            or value['complete'] is not False or value['selection_is_authorization'] is not False
            or type(value['available']) is not bool or value['available'] != bool(value['items'])):
        invalid()
    # Reuse exact profile/pin validation, without inventing transport evidence.
    document = None if value['document'] is None else metadata(value['document'])
    items, modes, refs = value['items'], set(), set()
    if type(items) is not list or len(items) > 2 or type(value['unavailable']) is not list:
        invalid()
    for item in items:
        if type(item) is not dict or set(item) != {'profile_ref', 'profile'} or document is None:
            invalid()
        profile = project_profile(item['profile'], document)
        digest = hashlib.sha256(canonical(profile).encode()).hexdigest()
        if item['profile_ref'] != digest or digest in refs or profile['mode'] in modes:
            invalid()
        refs.add(digest)
        modes.add(profile['mode'])
    for absent in value['unavailable']:
        if (type(absent) is not dict or set(absent) != {'mode', 'code'} or type(absent['mode']) is not str
                or absent['mode'] not in MODES or absent['mode'] in modes
                or absent['code'] != ('RAG_DOCUMENT_UNAVAILABLE' if document is None else 'RAG_TEMPLATE_UNAVAILABLE')):
            invalid()
        modes.add(absent['mode'])
    if modes != MODES:
        invalid()
    result = {'protocol': 'builder-rag-planning-context-v1',
              'status': 'verified_matches' if items else 'no_verified_matches',
              'items': deepcopy(items), 'complete': False, 'selection_is_authorization': False}
    result['context_digest'] = hashlib.sha256(canonical(result).encode()).hexdigest()
    if len(canonical(result).encode()) > 6144:
        raise HTTPException(503, {'code': 'RAG_CANDIDATES_EXCEEDED'})
    return result


async def build_candidates(sid: str, request: Request, op: Operator, query: str | None = None):
    """Future planning-context service, no current v4 caller or config mutation."""
    if op.role < Role.ADMIN:
        raise HTTPException(403, 'requires ADMIN')
    if set(request.query_params) - {'query'} or any(len(request.query_params.getlist(key)) != 1 for key in request.query_params):
        raise HTTPException(400, 'RAG candidate scope overrides not accepted')
    if 'query' in request.query_params and request.query_params['query'] != query:
        raise HTTPException(400, 'RAG candidate query binding invalid')
    if query is not None and (type(query) is not str or not 1 <= len(query) <= 2000 or not query.strip()):
        raise HTTPException(422, 'RAG candidate query must be bounded nonblank text')
    try:
        async with asyncio.timeout(WALL_SECONDS):
            token, agent, version = await profiles.target(sid, request, op, {'query'})
            try:
                async with httpx.AsyncClient(timeout=27, transport=_transport, follow_redirects=False) as client:
                    reply = await client.get(_runtime_base() + '/v1/builder/rag/candidate-profiles',
                                             headers={'Authorization': 'Bearer ' + token},
                                             params={'query': query} if query is not None else None)
            except httpx.HTTPError as exc:
                raise HTTPException(502, 'Current RAG candidate source unavailable') from exc
            if reply.status_code != 200:
                if _ambiguous_source(reply):
                    raise HTTPException(409, {'code': 'BUILDER_RAG_DOCUMENT_AMBIGUOUS'})
                status = reply.status_code if reply.status_code in {401, 403, 404, 409, 422, 503} else 502
                raise HTTPException(status, 'Current RAG candidate source refused; no fallback or generated answer')
            if len(reply.content) > 16384:
                raise HTTPException(503, {'code': 'RAG_CANDIDATES_EXCEEDED'})
            try:
                value = project(reply.json(), op)
            except (ValueError, TypeError, RecursionError) as exc:
                raise HTTPException(502, 'Current RAG candidate data invalid') from exc
            async with db.SessionLocal() as session:
                current = await sessions.owned_session(session, sid, op)
                if (current.agent_id, current.version) != (agent, version):
                    raise HTTPException(409, 'Current session target changed')
            result = {'protocol': 'builder-session-rag-candidate-profiles-v1', 'session_id': sid,
                      'tenant_id': op.tenant, 'user_id': op.user, 'agent_id': agent, 'version': version,
                      **value, 'available': bool(value['items']), 'complete': False, 'selection_is_authorization': False}
            if len(canonical(result).encode()) > 16384:
                raise HTTPException(503, {'code': 'RAG_CANDIDATES_EXCEEDED'})
            return result
    except TimeoutError as exc:
        raise HTTPException(503, {'code': 'RAG_CANDIDATES_TIMEOUT'}) from exc


@router.get('/{sid}/rag-candidate-profiles')
async def candidates(sid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    if request.headers.get('content-length', '0') != '0' or request.headers.get('transfer-encoding'):
        raise HTTPException(422, 'RAG candidates accept no caller body or catalog')
    return await build_candidates(sid, request, op, request.query_params.get('query'))
