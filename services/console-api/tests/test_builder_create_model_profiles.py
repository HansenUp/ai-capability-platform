import asyncio
from functools import partial
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from console_api import builder_create_model_profiles as bridge


def setup(c, monkeypatch, *, mutate=None, status=200, revoke=False):
    tenant = uuid4().hex
    headers = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': tenant,
               'X-AI-User-Token': 'synthetic-current-human'}
    digest = 'a' * 64
    value = {'protocol': 'builder-model-profiles-v1', 'tenant_id': tenant, 'subject': 'human:alice',
             'scope_id': 'c' * 64, 'available': True, 'complete': False, 'selection_is_execution_permission': False,
             'metadata': {'model_id': 'local', 'revision': 'b' * 40, 'manifest_digest': digest},
             'profiles': [{'profile_id': 'local-standalone-generation-v1', 'model_alias': 'local-qwen', 'harness': 'mock',
                           'config': {'data_class': 'public', 'tools': [], 'local_generation': {
                               'policy': 'locked-local-chat-v1', 'model_digest': digest}},
                           'incompatible_features': bridge.INCOMPATIBLE,
                           'scope': 'locked local standalone generation; not the Builder planning model'}]}
    if mutate:
        mutate(value)
    identities, calls = [], []
    async def identity(token, op):
        identities.append(op.user)
        if token != 'synthetic-current-human' or op.user != 'alice' or op.tenant != tenant or (revoke and len(identities) > 1):  # noqa: S105
            raise HTTPException(403, 'not current human')
    def remote(request):
        calls.append(request.url.path)
        assert request.method == 'GET' and not request.url.query and not request.content
        assert request.headers['authorization'] == 'Bearer synthetic-current-human'
        return httpx.Response(status, json=value)
    monkeypatch.setattr(bridge, '_identity', identity)
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(remote))
    app = FastAPI()
    app.include_router(bridge.router)
    async def invoke(overrides=None, query='', content=None):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://independent') as api:
            return await api.request('GET', '/builder/create-context/model-profiles' + query,
                                     headers=headers if overrides is None else overrides, content=content)
    def read(**kwargs):
        return c.portal.call(partial(invoke, **kwargs))
    return headers, read, calls, identities


def test_verified_template_without_agent_or_session_has_no_writes(c, monkeypatch):
    h, read, calls, identities = setup(c, monkeypatch)
    before = c.get('/builder/sessions', headers=h).json()
    reply = read()
    assert reply.status_code == 200, reply.text
    data = reply.json()
    assert data['protocol'] == 'builder-create-model-profiles-v1'
    assert data['tenant_id'] == h['X-Console-Tenant'] and data['user_id'] == 'alice'
    assert not {'session_id', 'agent_id', 'version'} & data.keys()
    assert data['profiles'][0]['config']['local_generation']['model_digest'] == data['metadata']['manifest_digest']
    assert data['selection_is_execution_permission'] is False and data['complete'] is False
    assert calls == ['/v1/builder/model-profiles'] and identities == ['alice', 'alice']
    assert c.get('/builder/sessions', headers=h).json() == before
    assert c.get('/agents', headers=h).json() == []
    assert reply.headers['cache-control'] == 'no-store'


def test_missing_model_is_explicit_unavailable(c, monkeypatch):
    def mutate(value):
        value.update(available=False, profiles=[])
    _, read, _, _ = setup(c, monkeypatch, mutate=mutate)
    value = read().json()
    assert value['available'] is False and value['profiles'] == []


@pytest.mark.parametrize('status', [401, 403, 404, 409, 503])
def test_source_denial_not_fallback(c, monkeypatch, status):
    _, read, _, _ = setup(c, monkeypatch, status=status)
    assert read().status_code == status


@pytest.mark.parametrize('change', ['subject', 'tenant', 'digest', 'tools', 'extra', 'path', 'oversize'])
def test_bad_template_never_selectable(c, monkeypatch, change):
    def mutate(value):
        if change == 'subject':
            value['subject'] = 'human:bob'
        elif change == 'tenant':
            value['tenant_id'] = 'other'
        elif change == 'digest':
            value['profiles'][0]['config']['local_generation']['model_digest'] = 'f' * 64
        elif change == 'tools':
            value['profiles'][0]['config']['tools'] = ['tool']
        elif change == 'extra':
            value['profiles'][0]['config']['unknown_field'] = 'redacted'
        elif change == 'path':
            value['metadata']['path'] = '/not-public'
        else:
            value['metadata']['model_id'] = 'x' * 17000
    _, read, _, _ = setup(c, monkeypatch, mutate=mutate)
    assert read().status_code == 502


def test_current_human_rechecked_after_model_verification(c, monkeypatch):
    _, read, calls, identities = setup(c, monkeypatch, revoke=True)
    reply = read()
    assert reply.status_code == 403 and 'profiles' not in reply.json()
    assert len(calls) == 1 and len(identities) == 2


@pytest.mark.parametrize('change', ['role', 'user', 'tenant', 'token', 'query', 'body'])
def test_no_caller_scope_or_privilege_injection(c, monkeypatch, change):
    h, read, calls, _ = setup(c, monkeypatch)
    if change == 'query':
        result = read(query='?agent_id=owned')
    elif change == 'body':
        result = read(content=b'{}')
    else:
        key, value = {'role': ('X-Console-Role', 'USER'), 'user': ('X-Console-User', 'bob'),
                      'tenant': ('X-Console-Tenant', 'other'), 'token': ('X-AI-User-Token', '')}[change]
        result = read(overrides=h | {key: value})
    assert result.status_code in {400, 401, 403}
    assert calls == []


def test_whole_wall_timeout_fails_closed_without_returning_template(c, monkeypatch):
    _, read, calls, _ = setup(c, monkeypatch)
    stopped = []
    async def identity(*args):
        try:
            await asyncio.sleep(10)
        finally:
            stopped.append(True)
    monkeypatch.setattr(bridge, '_identity', identity)
    monkeypatch.setattr(bridge, 'WALL_SECONDS', 0.02)
    reply = read()
    assert reply.status_code == 503
    assert reply.json()['detail']['code'] == 'BUILDER_CREATE_MODEL_PROFILES_TIMEOUT'
    assert stopped == [True] and calls == []
