"""Independent ASGI candidate router; not wired into current v4 context."""
import asyncio
import hashlib
import json
from copy import deepcopy
from functools import partial
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from console_api import builder_rag_candidates as bridge
from console_api.auth import Operator, Role


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def setup(c, monkeypatch, *, mutate=None, status=200, stream=None):
    tenant = uuid4().hex
    headers = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': tenant,
               'X-AI-User-Token': 'synthetic-current-user'}
    sid = c.post('/builder/sessions', headers=headers, json={'agent_id': 'candidate-only', 'version': '1'}).json()['session']['id']
    document = {'document_id': str(uuid4()), 'version': '1', 'filename': 'public-exhibit.txt', 'sha256': 'a' * 64,
                'content_sha256': 'b' * 64, 'parser_version': 'synthetic-txt-char512-overlap64-v1',
                'status': 'indexed', 'synthetic': True, 'chunk_count': 1, 'byte_length': 90,
                'neural_index_digest': 'c' * 64, 'embedding_manifest_digest': 'd' * 64, 'reranker_manifest_digest': 'e' * 64}
    items = []
    for mode in ('keyword', 'neural_generation'):
        ref = {key: document[key] for key in ('document_id', 'version', 'sha256')} | {'top_k': 3}
        if mode == 'neural_generation':
            ref.update(search={'mode': 'hybrid', 'rerank': True, 'vector_index_digest': 'c' * 64,
                'neural': {'embedding_digest': 'd' * 64, 'reranker_digest': 'e' * 64}},
                generation={'model_digest': '1' * 64,
                    'evaluation': {'model_digest': '2' * 64, 'policy_version': 'cited-claims-nli-v1'}})
        profile = {'profile_id': bridge.PROFILE_IDS[mode], 'mode': mode, 'document': deepcopy(document),
                   'model_alias': 'default-chat', 'harness': 'mock',
                   'config': {'data_class': 'public', 'tools': [], 'synthetic_rag': ref}}
        items.append({'profile_ref': hashlib.sha256(canonical(profile).encode()).hexdigest(), 'profile': profile})
    value = {'protocol': 'builder-rag-candidate-profiles-v1', 'document': document, 'items': items,
             'unavailable': [], 'complete': False, 'selection_is_authorization': False,
             'evidence': {'scope_id': 'f' * 64, 'tenant_id': tenant, 'subject': 'human:alice', 'checks': {},
                          'local_synthetic_only': True, 'executes_actions': False, 'context_is_authorization': False}}
    if mutate:
        mutate(value)
    calls = []
    async def identity(token, op):
        if token != 'synthetic-current-user' or op.user != 'alice' or op.tenant != tenant:  # noqa: S105 - fixture
            raise HTTPException(403, 'current human mismatch')
        return 'human:alice'
    def remote(request):
        calls.append((request.method, request.url.path))
        assert request.method == 'GET' and not request.url.query and not request.content
        assert request.headers['authorization'] == 'Bearer synthetic-current-user'
        return httpx.Response(status, stream=stream) if stream else httpx.Response(status, json=value)
    monkeypatch.setattr(bridge.profiles, '_identity', identity)
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(remote))
    app = FastAPI()
    app.include_router(bridge.router)  # Isolated router, no production main edit.
    async def invoke(method='GET', query='', override=None, content=None):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://independent') as api:
            return await api.request(method, f'/builder/sessions/{sid}/rag-candidate-profiles' + query,
                                     headers=headers if override is None else override, content=content)
    def request(**kwargs):
        return c.portal.call(partial(invoke, **kwargs))
    return headers, sid, request, calls, value


def rehash(value):
    for item in value['items']:
        item['profile_ref'] = hashlib.sha256(canonical(item['profile']).encode()).hexdigest()


def test_v5_observation_exact_digest_and_detached_profiles(c, monkeypatch):
    h, sid, request, _, _ = setup(c, monkeypatch)
    envelope = request().json()
    op = Operator('alice', h['X-Console-Tenant'], Role.ADMIN)
    result = bridge.planning_observation(envelope, sid=sid, agent='candidate-only', version='1', op=op)
    assert set(result) == {'protocol', 'status', 'items', 'complete', 'selection_is_authorization', 'context_digest'}
    assert result['protocol'] == 'builder-rag-planning-context-v1'
    assert result['status'] == 'verified_matches'
    # Cross-package pure contract validation; no planner/native execution.
    from runtime.execution.builder_rag_patch_v5 import RagObservationContext
    assert RagObservationContext.model_validate(result).model_dump(mode='json') == result
    digest = result.pop('context_digest')
    assert digest == hashlib.sha256(canonical(result).encode()).hexdigest()
    assert result['items'] == envelope['items']
    result['items'][0]['profile']['config']['tools'].append('not-applied')
    assert envelope['items'][0]['profile']['config']['tools'] == []


@pytest.mark.parametrize('change', ['scope', 'target', 'extra', 'ref', 'pin', 'authorization', 'availability'])
def test_v5_observation_rejects_stale_or_unverified_reader(c, monkeypatch, change):
    h, sid, request, _, _ = setup(c, monkeypatch)
    value = request().json()
    if change == 'scope':
        value['user_id'] = 'bob'
    elif change == 'target':
        value['version'] = '2'
    elif change == 'extra':
        value['actions'] = []
    elif change == 'ref':
        value['items'][0]['profile_ref'] = '0' * 64
    elif change == 'pin':
        value['items'][0]['profile']['config']['synthetic_rag']['sha256'] = '0' * 64
        rehash(value)
    elif change == 'authorization':
        value['selection_is_authorization'] = True
    else:
        value['available'] = False
    with pytest.raises(HTTPException) as exc:
        bridge.planning_observation(value, sid=sid, agent='candidate-only', version='1',
                                    op=Operator('alice', h['X-Console-Tenant'], Role.ADMIN))
    assert exc.value.status_code == 502


def test_v5_observation_no_document_is_explicit_non_authorization(c, monkeypatch):
    def mutate(value):
        value.update(document=None, items=[], unavailable=[{'mode': mode, 'code': 'RAG_DOCUMENT_UNAVAILABLE'}
                                                         for mode in sorted(bridge.MODES)])
    h, sid, request, _, _ = setup(c, monkeypatch, mutate=mutate)
    value = bridge.planning_observation(request().json(), sid=sid, agent='candidate-only', version='1',
                                       op=Operator('alice', h['X-Console-Tenant'], Role.ADMIN))
    assert value['status'] == 'no_verified_matches' and value['items'] == []
    assert value['complete'] is False and value['selection_is_authorization'] is False


def test_two_mode_observations_are_bound_and_do_not_apply_or_clear_existing_extensions(c, monkeypatch):
    h, sid, request, calls, _ = setup(c, monkeypatch)
    saved = {'agent_id': 'candidate-only', 'version': '1', 'system_prompt': 'public', 'model_alias': 'default-chat',
             'harness': None, 'config': {'tools': [], 'x_extension': {'keep': [False, 0, None]}}}
    assert c.post('/agents', headers=h, json=saved).status_code == 201
    before = c.get('/agents', headers=h).json()
    response = request()
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['session_id'] == sid and data['tenant_id'] == h['X-Console-Tenant'] and data['user_id'] == 'alice'
    assert data['agent_id'] == 'candidate-only' and data['version'] == '1'
    assert data['available'] is True and data['complete'] is False and data['selection_is_authorization'] is False
    assert {item['profile']['mode'] for item in data['items']} == {'keyword', 'neural_generation'}
    for item in data['items']:
        assert item['profile_ref'] == hashlib.sha256(canonical(item['profile']).encode()).hexdigest()
    assert len(canonical(data['items']).encode()) <= 6144 and len(canonical(data).encode()) <= 16384
    assert calls == [('GET', '/v1/builder/rag/candidate-profiles')]
    assert c.get('/agents', headers=h).json() == before
    assert c.get('/builder/sessions/' + sid, headers=h).json()['actions'] == []
    assert response.headers['cache-control'] == 'no-store'


@pytest.mark.parametrize('no_document', [False, True])
def test_explicit_missing_document_or_neural_mode_does_not_fake_fallback(c, monkeypatch, no_document):
    def mutate(value):
        if no_document:
            value['document'], value['items'] = None, []
            value['unavailable'] = [{'mode': mode, 'code': 'RAG_DOCUMENT_UNAVAILABLE'} for mode in bridge.MODES]
        else:
            value['items'] = value['items'][:1]
            value['unavailable'] = [{'mode': 'neural_generation', 'code': 'RAG_TEMPLATE_UNAVAILABLE'}]
    h, _, request, _, _ = setup(c, monkeypatch, mutate=mutate)
    response = request()
    assert response.status_code == 200
    assert response.json()['available'] is (not no_document)
    if no_document:
        assert response.json()['document'] is None and response.json()['items'] == []
    else:
        assert len(response.json()['items']) == 1 and response.json()['items'][0]['profile']['mode'] == 'keyword'
    assert c.get('/agents', headers=h).json() == []


@pytest.mark.parametrize('status', [401, 403, 404, 409, 503])
def test_source_rejection_is_not_authorized_empty_catalog(c, monkeypatch, status):
    _, _, request, calls, _ = setup(c, monkeypatch, status=status)
    response = request()
    assert response.status_code == status and 'profile_ref' not in response.text
    assert calls == [('GET', '/v1/builder/rag/candidate-profiles')]


@pytest.mark.parametrize('change', ['user', 'tenant', 'role', 'token'])
def test_current_scope_and_owner_before_any_catalog_rpc(c, monkeypatch, change):
    h, _, request, calls, _ = setup(c, monkeypatch)
    keys = {'user': ('X-Console-User', 'bob'), 'tenant': ('X-Console-Tenant', 'other'),
            'role': ('X-Console-Role', 'USER'), 'token': ('X-AI-User-Token', 'wrong')}
    field, value = keys[change]
    response = request(override=h | {field: value})
    assert response.status_code in {403, 404} and calls == []


@pytest.mark.parametrize('bad', ['subject', 'scope', 'complete', 'count', 'missing_mode', 'duplicate_mode',
    'ref', 'document', 'content', 'metadata_path', 'model_inventory', 'extra_config', 'source_pin', 'index_pin', 'model_pin'])
def test_strict_profile_digest_source_and_bounded_projection(c, monkeypatch, bad):
    def mutate(value):
        profile = value['items'][1]['profile']
        if bad == 'subject':
            value['evidence']['subject'] = 'human:bob'
        elif bad == 'scope':
            value['evidence']['scope_id'] = 'invalid'
        elif bad == 'complete':
            value['complete'] = True
        elif bad == 'count':
            value['items'] *= 2
        elif bad == 'missing_mode':
            value['items'] = value['items'][:1]
        elif bad == 'duplicate_mode':
            value['items'][1] = deepcopy(value['items'][0])
        elif bad == 'ref':
            value['items'][0]['profile_ref'] = '0' * 64
        elif bad == 'document':
            value['document']['sha256'] = '0' * 64
        elif bad == 'content':
            profile['document']['content'] = 'PRIVATE_SOURCE'
        elif bad == 'metadata_path':
            value['document']['parser_version'] = '/private/machine/file'
        elif bad == 'model_inventory':
            profile['models'] = ['/private/model-path']
        elif bad == 'extra_config':
            profile['config']['hooks'] = ['unsafe']
        elif bad == 'source_pin':
            profile['config']['synthetic_rag']['sha256'] = '0' * 64
        elif bad == 'index_pin':
            profile['config']['synthetic_rag']['search']['neural']['embedding_digest'] = '0' * 64
        else:
            profile['config']['synthetic_rag']['generation']['model_digest'] = 'bad'
        if bad not in {'ref', 'count', 'duplicate_mode'}:
            rehash(value)  # A new hash cannot authorize a bad shape or other source.
    _, _, request, _, _ = setup(c, monkeypatch, mutate=mutate)
    response = request()
    assert response.status_code == 502, response.text
    assert 'PRIVATE_SOURCE' not in response.text and '/private/' not in response.text


def test_body_size_and_caller_selectors_are_rejected(c, monkeypatch):
    def mutate(value):
        value['padding'] = 'x' * 17000
    _, _, request, calls, _ = setup(c, monkeypatch, mutate=mutate)
    assert request().status_code == 503
    count = len(calls)
    for query in ['?limit=2', '?document_id=foreign', '?tenant_id=other']:
        assert request(query=query).status_code == 400
    assert request(content=b'{"catalog":[]}').status_code == 422
    assert request(method='POST').status_code == 405
    assert len(calls) == count


def test_current_target_access_is_rechecked_after_rpc(c, monkeypatch):
    _, _, request, _, _ = setup(c, monkeypatch)
    original, checks = bridge.sessions.owned_session, []
    async def revoked(*args):
        checks.append(True)
        if len(checks) == 2:
            raise HTTPException(403, 'current assignment revoked')
        return await original(*args)
    monkeypatch.setattr(bridge.sessions, 'owned_session', revoked)
    response = request()
    assert response.status_code == 403 and 'profile_ref' not in response.text


def test_total_deadline_cancels_slow_source_without_any_fallback_rpc(c, monkeypatch):
    class Drip(httpx.AsyncByteStream):
        def __init__(self):
            self.ticks, self.closed = 0, False
        async def __aiter__(self):
            for _ in range(40):
                await asyncio.sleep(0.005)
                self.ticks += 1
                yield b' '
        async def aclose(self):
            self.closed = True
    stream = Drip()
    _, _, request, calls, _ = setup(c, monkeypatch, stream=stream)
    monkeypatch.setattr(bridge, 'WALL_SECONDS', 0.03)
    response = request()
    assert response.status_code == 503 and response.json()['detail']['code'] == 'RAG_CANDIDATES_TIMEOUT'
    assert stream.closed is True and stream.ticks < 40
    assert len(calls) == 1
