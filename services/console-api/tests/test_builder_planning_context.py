from uuid import uuid4

import pytest
from fastapi import HTTPException

from console_api import builder_planning_context as context
from console_api.builder_contracts import payload_digest


def setup(c, monkeypatch):
    h = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": uuid4().hex,
         "X-AI-User-Token": "synthetic"}
    sid = c.post('/builder/sessions', headers=h, json={"agent_id": "new", "version": "1"}).json()['session']['id']
    async def identity(*args):
        return 'human:alice'
    monkeypatch.setattr(context.catalogs.capabilities, '_identity', identity)
    async def tools(*args):
        return {"status": "verified_current_catalog", "catalog": {"tools": [
            {"id": "tool-id", "name": "read_weather", "private_schema": "excluded"}]}}
    async def skills(*args):
        return {"status": "unsupported", "catalog": {}}
    async def resources(*args):
        return {"status": "verified_current_catalog", "catalog": {"items": [
            {"kind": "knowledge", "resource_id": "doc", "version": "1", "sha256": "a" * 64, "body": "excluded"}]}}
    monkeypatch.setattr(context.catalogs, 'tools', tools)
    monkeypatch.setattr(context.catalogs, 'skills', skills)
    monkeypatch.setattr(context.catalogs, 'resources', resources)
    async def models(*args):
        return {'protocol': 'builder-session-model-profiles-v1', 'session_id': sid,
                'tenant_id': h['X-Console-Tenant'], 'user_id': 'alice', 'agent_id': 'new', 'version': '1',
                'available': False, 'profiles': [], 'complete': False, 'selection_is_execution_permission': False}
    monkeypatch.setattr(context.builder_model_profiles, 'profiles', models)
    return h, sid


def test_projection_is_bounded_pinned_and_not_an_authorization(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    reply = c.get(f'/builder/sessions/{sid}/planning-context?query=weather', headers=h)
    assert reply.status_code == 200, reply.text
    value = reply.json()['capabilities']
    assert value['tools']['items'] == [{'id': 'tool-id', 'name': 'read_weather'}]
    assert value['resources']['items'][0]['sha256'] == 'a' * 64
    assert 'excluded' not in reply.text
    assert value['skills']['status'] == 'unsupported'
    assert value['complete'] is False and value['selection_is_authorization'] is False
    assert value['context_digest'] == payload_digest({k: v for k, v in value.items() if k != 'context_digest'})
    assert c.get('/agents', headers=h).json() == []


@pytest.mark.parametrize('status', [401, 403, 409])
def test_denial_and_snapshot_conflict_are_not_empty_success(c, monkeypatch, status):
    h, sid = setup(c, monkeypatch)
    async def denied(*args):
        raise HTTPException(status, 'denied')
    monkeypatch.setattr(context.catalogs, 'tools', denied)
    assert c.get(f'/builder/sessions/{sid}/planning-context?query=x', headers=h).status_code == status


def test_unavailable_category_is_explicit_and_scope_override_rejected(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    async def unavailable(*args):
        raise HTTPException(503, 'offline')
    monkeypatch.setattr(context.catalogs, 'tools', unavailable)
    path = f'/builder/sessions/{sid}/planning-context?query=x'
    result = c.get(path, headers=h).json()
    assert result['capabilities']['tools'] == {'status': 'unavailable', 'items': []}
    assert result['failures']['tools']['status_code'] == 503
    assert c.get(path + '&agent_id=foreign', headers=h).status_code == 400
    assert c.get(path, headers=h | {'X-Console-User': 'bob'}).status_code == 404


def target_model(h, sid):
    return {'protocol': 'builder-session-model-profiles-v1', 'session_id': sid,
            'tenant_id': h['X-Console-Tenant'], 'user_id': 'alice', 'agent_id': 'new', 'version': '1',
            'available': True, 'profiles': [{'profile_id': 'local-standalone-generation-v1',
                'model_alias': 'local-qwen', 'harness': 'mock', 'config': {'data_class': 'public', 'tools': [],
                'local_generation': {'policy': 'locked-local-chat-v1', 'model_digest': 'a' * 64}}}],
            'metadata': {'model_id': 'verified-local-target', 'revision': 'b' * 40, 'manifest_digest': 'a' * 64},
            'complete': False, 'selection_is_execution_permission': False}


def test_verified_model_profile_projection_is_bound_and_hashed(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    async def models(*args):
        return target_model(h, sid)
    monkeypatch.setattr(context.builder_model_profiles, 'profiles', models)
    response = c.get(f'/builder/sessions/{sid}/planning-context?query=local', headers=h)
    assert response.status_code == 200, response.text
    caps = response.json()['capabilities']
    model = caps['models']['items'][0]
    assert caps['models']['status'] == 'verified_matches'
    assert model['manifest_digest'] == model['config']['local_generation']['model_digest']
    assert caps['context_digest'] == payload_digest({k:v for k,v in caps.items() if k != 'context_digest'})
    assert c.get('/agents', headers=h).json() == []


@pytest.mark.parametrize('mutation', ['digest', 'owner', 'tools', 'multiple'])
def test_model_projection_rejects_unbound_or_incompatible_profiles(c, monkeypatch, mutation):
    h, sid = setup(c, monkeypatch)
    async def models(*args):
        value = target_model(h, sid)
        if mutation == 'digest':
            value['profiles'][0]['config']['local_generation']['model_digest'] = 'c' * 64
        elif mutation == 'owner':
            value['user_id'] = 'bob'
        elif mutation == 'tools':
            value['profiles'][0]['config']['tools'] = ['not-compatible']
        else:
            value['profiles'].append(value['profiles'][0])
        return value
    monkeypatch.setattr(context.builder_model_profiles, 'profiles', models)
    assert c.get(f'/builder/sessions/{sid}/planning-context?query=local', headers=h).status_code == 502


def test_revoked_model_source_is_not_unavailable_empty_success(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    async def denied(*args):
        raise HTTPException(403, 'revoked model source')
    monkeypatch.setattr(context.builder_model_profiles, 'profiles', denied)
    assert c.get(f'/builder/sessions/{sid}/planning-context?query=local', headers=h).status_code == 403
