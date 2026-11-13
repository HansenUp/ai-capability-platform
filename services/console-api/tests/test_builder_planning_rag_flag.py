import asyncio

import pytest
from fastapi import HTTPException
from test_builder_planning_context import setup

from console_api import builder_planning_context as context
from console_api.builder_contracts import canonical_json, payload_digest


def test_flag_off_preserves_original_canonical_snapshot(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    monkeypatch.delenv('BUILDER_PLANNING_RAG_CONTEXT', raising=False)
    async def forbidden(*args):
        raise AssertionError('disabled path must never read RAG')
    monkeypatch.setattr(context.builder_rag_candidates, 'build_candidates', forbidden)
    path = f'/builder/sessions/{sid}/planning-context?query=weather'
    first = c.get(path, headers=h).json()['capabilities']
    expected = {'protocol': 'builder-planning-context-v1', 'query': 'weather',
                'tools': {'status': 'verified_matches', 'items': [{'id': 'tool-id', 'name': 'read_weather'}]},
                'skills': {'status': 'unsupported', 'items': []},
                'resources': {'status': 'verified_matches', 'items': [{'kind': 'knowledge', 'resource_id': 'doc',
                              'version': '1', 'sha256': 'a' * 64}]},
                'models': {'status': 'unavailable', 'items': []}, 'complete': False,
                'selection_is_authorization': False}
    expected['context_digest'] = payload_digest(expected)
    assert canonical_json(first) == canonical_json(expected)
    monkeypatch.setenv('BUILDER_PLANNING_RAG_CONTEXT', '0')
    assert canonical_json(c.get(path, headers=h).json()['capabilities']) == canonical_json(expected)


@pytest.mark.parametrize('flag,policy', [('yes', 'builder-typed-patch-v5'), ('', 'builder-typed-patch-v5'),
                                      ('1', 'builder-typed-patch-v4'), ('1', ''), ('1', 'builder-declarative-intent-v999')])
def test_invalid_flag_or_mismatched_policy_fails_closed(c, monkeypatch, flag, policy):
    h, sid = setup(c, monkeypatch)
    monkeypatch.setenv('BUILDER_PLANNING_RAG_CONTEXT', flag)
    monkeypatch.setenv('RUNTIME_BUILDER_PLANNING_POLICY', policy)
    result = c.get(f'/builder/sessions/{sid}/planning-context?query=x', headers=h)
    assert result.status_code == 503
    assert result.json()['detail']['code'] == 'BUILDER_RAG_CONTEXT_CONFIGURATION_INVALID'


def test_rag_read_remains_inside_original_whole_context_wall(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    monkeypatch.setenv('BUILDER_PLANNING_RAG_CONTEXT', '1')
    monkeypatch.setenv('RUNTIME_BUILDER_PLANNING_POLICY', 'builder-typed-patch-v5')
    monkeypatch.setattr(context, 'CONTEXT_WALL_SECONDS', 0.02)
    stopped = []
    async def slow(*args):
        try:
            await asyncio.sleep(10)
        finally:
            stopped.append(True)
    monkeypatch.setattr(context.builder_rag_candidates, 'build_candidates', slow)
    result = c.get(f'/builder/sessions/{sid}/planning-context?query=x', headers=h)
    assert result.status_code == 503
    assert result.json()['detail']['code'] == 'BUILDER_CONTEXT_TIMEOUT'
    assert stopped == [True]


@pytest.mark.parametrize('status', [200, 401, 403, 404, 409, 502, 503])
@pytest.mark.parametrize('policy', ['builder-typed-patch-v5', 'builder-declarative-intent-v6', 'builder-declarative-intent-v7'])
def test_enabled_optional_source_is_typed_and_denials_not_empty(c, monkeypatch, status, policy):
    h, sid = setup(c, monkeypatch)
    monkeypatch.setenv('BUILDER_PLANNING_RAG_CONTEXT', '1')
    monkeypatch.setenv('RUNTIME_BUILDER_PLANNING_POLICY', policy)
    calls = []
    async def source(*args):
        calls.append(1)
        if status != 200:
            raise HTTPException(status, 'source refused')
        return {'protocol': 'builder-session-rag-candidate-profiles-v1', 'session_id': sid,
                'tenant_id': h['X-Console-Tenant'], 'user_id': 'alice', 'agent_id': 'new', 'version': '1',
                'document': None, 'items': [], 'unavailable': [
                    {'mode': mode, 'code': 'RAG_DOCUMENT_UNAVAILABLE'} for mode in ('keyword', 'neural_generation')],
                'available': False, 'complete': False, 'selection_is_authorization': False}
    monkeypatch.setattr(context.builder_rag_candidates, 'build_candidates', source)
    result = c.get(f'/builder/sessions/{sid}/planning-context?query=x', headers=h)
    assert calls == [1]
    if status in {401, 403, 404, 409}:
        assert result.status_code == status
        return
    assert result.status_code == 200, result.text
    data = result.json()
    assert data['capabilities']['protocol'] == 'builder-planning-context-v2'
    observed = data['capabilities']['rag_profiles']
    from runtime.execution.builder_rag_patch_v5 import RagObservationContext
    assert RagObservationContext.model_validate(observed).model_dump(mode='json') == observed
    assert observed['status'] == ('no_verified_matches' if status == 200 else 'unavailable')
    assert ('rag_profiles' in data['failures']) == (status != 200)
    assert c.get('/agents', headers=h).json() == []
