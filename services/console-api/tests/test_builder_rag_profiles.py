"""Real Console transactions/auth envelopes, mocked read-only Runtime transport."""
import json
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from console_api import builder_rag_profiles as bridge


def setup(c, monkeypatch, *, mutation=None, status=None, validate_status=None):
    tenant = uuid4().hex
    headers = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': tenant,
               'X-AI-User-Token': 'token-alice-' + tenant}
    sid = c.post('/builder/sessions', headers=headers, json={'agent_id': 'rag-unpersisted', 'version': '1'}).json()['session']['id']
    doc = {'document_id': str(uuid4()), 'version': '1', 'filename': 'public.txt', 'sha256': 'a' * 64,
           'content_sha256': 'b' * 64, 'parser_version': 'txt-v1', 'status': 'indexed', 'synthetic': True,
           'chunk_count': 2, 'byte_length': 100, 'content': 'must not leak', 'path': '/must/not/leak',
           'neural_index_digest': 'c' * 64, 'embedding_manifest_digest': 'd' * 64, 'reranker_manifest_digest': 'e' * 64}
    evidence = {'scope_id': 'f' * 64, 'tenant_id': tenant, 'subject': 'human:alice'}
    reads = []

    async def identity(token, op):
        if token != 'token-' + op.user + '-' + op.tenant:
            raise HTTPException(403, 'signed human mismatch')

    def handler(request):
        reads.append((request.method, request.url.path))
        assert request.headers['authorization'] == 'Bearer ' + headers['X-AI-User-Token']
        if status is not None:
            return httpx.Response(status)
        if request.url.path.endswith('/documents'):
            value = {'protocol': 'builder-rag-documents-v1', 'items': [deepcopy(doc)], 'complete': False,
                     'selection_is_authorization': False, 'evidence': deepcopy(evidence)}
        elif request.url.path == '/v1/rag/validate':
            if validate_status is not None:
                return httpx.Response(validate_status)
            config = json.loads(request.content)['config']
            return httpx.Response(200, json={'protocol': 'synthetic-rag-v1', 'reference': config['synthetic_rag']})
        else:
            body = json.loads(request.content)
            assert set(body) == {'document_id', 'version', 'sha256', 'mode'}
            ref = {key: doc[key] for key in ('document_id', 'version', 'sha256')} | {'top_k': 3}
            if body['mode'] == 'neural_generation':
                ref.update(search={'mode': 'hybrid', 'rerank': True, 'vector_index_digest': 'c' * 64,
                                   'neural': {'embedding_digest': 'd' * 64, 'reranker_digest': 'e' * 64}},
                           generation={'model_digest': '1' * 64,
                                       'evaluation': {'model_digest': '2' * 64, 'policy_version': 'cited-claims-nli-v1'}})
            profile = {'profile_id': 'local-synthetic-keyword-v1' if body['mode'] == 'keyword' else 'local-neural-generation-v1',
                       'mode': body['mode'], 'document': deepcopy(doc), 'model_alias': 'default-chat', 'harness': 'mock',
                       'config': {'data_class': 'public', 'tools': [], 'synthetic_rag': ref}}
            value = {'protocol': 'builder-rag-profile-v1', 'profile': profile, 'evidence': deepcopy(evidence),
                     'selection_is_authorization': False}
        if mutation:
            mutation(value)
        return httpx.Response(200, json=value)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(bridge, '_identity', identity)
    monkeypatch.setattr(bridge.rag_mounts, '_identity', identity)
    monkeypatch.setattr(bridge, '_transport', transport)
    monkeypatch.setattr(bridge.rag_mounts, '_transport', transport)
    return headers, sid, doc, reads


def payload(doc, mode='keyword'):
    return {key: doc[key] for key in ('document_id', 'version', 'sha256')} | {'mode': mode}


@pytest.mark.parametrize('mode', ['keyword', 'neural_generation'])
def test_current_human_reads_template_without_agent_write_or_execution(c, monkeypatch, mode):
    h, sid, doc, reads = setup(c, monkeypatch)
    before = c.get('/builder/sessions/' + sid, headers=h).json()
    catalog = c.get(f'/builder/sessions/{sid}/rag-profiles/documents?limit=5', headers=h)
    assert catalog.status_code == 200, catalog.text
    assert catalog.json()['items'][0]['document_id'] == doc['document_id']
    assert 'content' not in catalog.json()['items'][0] and 'path' not in catalog.json()['items'][0]
    result = c.post(f'/builder/sessions/{sid}/rag-profiles', headers=h, json=payload(doc, mode))
    assert result.status_code == 200, result.text
    value = result.json()
    assert value['session_id'] == sid and value['tenant_id'] == h['X-Console-Tenant']
    assert value['user_id'] == 'alice' and value['agent_id'] == 'rag-unpersisted' and value['version'] == '1'
    assert value['available'] is True and value['complete'] is False and value['selection_is_authorization'] is False
    assert value['profile']['mode'] == mode and 'content' not in value['profile']['document']
    assert c.get('/agents', headers=h).json() == []
    assert c.get('/builder/sessions/' + sid, headers=h).json() == before
    assert reads == [('GET', '/v1/builder/rag/documents'), ('POST', '/v1/builder/rag/profiles'), ('POST', '/v1/rag/validate')]


@pytest.mark.parametrize('status', [401, 403, 404, 409, 503])
def test_current_source_denial_not_empty_success_or_mode_fallback(c, monkeypatch, status):
    h, sid, doc, reads = setup(c, monkeypatch, status=status)
    for path, data in [(f'/builder/sessions/{sid}/rag-profiles/documents', None),
                       (f'/builder/sessions/{sid}/rag-profiles', payload(doc, 'neural_generation'))]:
        response = c.get(path, headers=h) if data is None else c.post(path, headers=h, json=data)
        assert response.status_code == status
        assert response.json()['detail']['available'] is False
    assert len(reads) == 2


@pytest.mark.parametrize('change', ['human', 'tenant', 'role', 'token'])
def test_foreign_session_or_current_identity_cannot_read(c, monkeypatch, change):
    h, sid, doc, reads = setup(c, monkeypatch)
    if change == 'human':
        h['X-Console-User'] = 'bob'
        h['X-AI-User-Token'] = 'token-bob-' + h['X-Console-Tenant']
    elif change == 'tenant':
        h['X-Console-Tenant'] = 'foreign'
        h['X-AI-User-Token'] = 'token-alice-foreign'
    elif change == 'role':
        h['X-Console-Role'] = 'USER'
    else:
        h['X-AI-User-Token'] = 'wrong'
    assert c.get(f'/builder/sessions/{sid}/rag-profiles/documents', headers=h).status_code in {403, 404}
    assert c.post(f'/builder/sessions/{sid}/rag-profiles', headers=h, json=payload(doc)).status_code in {403, 404}
    assert reads == []


@pytest.mark.parametrize('bad', ['subject', 'tenant', 'oversize', 'count', 'metadata_pin'])
def test_invalid_catalog_identity_size_count_and_pins_fail_closed(c, monkeypatch, bad):
    def mutate(value):
        if bad in {'subject', 'tenant'}:
            value['evidence']['subject' if bad == 'subject' else 'tenant_id'] = 'foreign'
        elif bad == 'oversize':
            value['ignored'] = 'x' * 17000
        elif bad == 'count':
            value['items'] *= 6
        else:
            value['items'][0]['sha256'] = 'invalid'
    h, sid, _, _ = setup(c, monkeypatch, mutation=mutate)
    assert c.get(f'/builder/sessions/{sid}/rag-profiles/documents', headers=h).status_code == 502


@pytest.mark.parametrize('bad', ['docpin', 'mode', 'tools', 'extra_config', 'modelpin', 'neuralpin'])
def test_untrusted_template_cannot_supply_other_target_or_arbitrary_config(c, monkeypatch, bad):
    def mutate(value):
        item = value['profile']
        if bad == 'docpin':
            item['config']['synthetic_rag']['sha256'] = '0' * 64
        elif bad == 'mode':
            item['mode'] = 'keyword'
        elif bad == 'tools':
            item['config']['tools'] = ['write.tool']
        elif bad == 'extra_config':
            item['config']['local_generation'] = {'policy': 'not-allowed'}
        elif bad == 'modelpin':
            item['config']['synthetic_rag']['generation']['model_digest'] = 'bad'
        else:
            item['config']['synthetic_rag']['search']['neural']['embedding_digest'] = '0' * 64
    h, sid, doc, reads = setup(c, monkeypatch, mutation=mutate)
    assert c.post(f'/builder/sessions/{sid}/rag-profiles', headers=h, json=payload(doc, 'neural_generation')).status_code == 502
    assert all(path != '/v1/rag/validate' for _, path in reads)


def test_scope_overrides_duplicate_query_and_extra_input_do_not_reach_runtime(c, monkeypatch):
    h, sid, doc, reads = setup(c, monkeypatch)
    for query in ['tenant=foreign', 'agent_id=other', 'limit=1&limit=2']:
        assert c.get(f'/builder/sessions/{sid}/rag-profiles/documents?' + query, headers=h).status_code == 400
    assert c.get(f'/builder/sessions/{sid}/rag-profiles/documents?limit=6', headers=h).status_code == 422
    assert c.post(f'/builder/sessions/{sid}/rag-profiles', headers=h, json=payload(doc) | {'config': {}}).status_code == 422
    assert reads == []


@pytest.mark.parametrize('status', [403, 404, 409, 503])
def test_second_authoritative_rag_validation_cannot_be_skipped_or_downgraded(c, monkeypatch, status):
    h, sid, doc, reads = setup(c, monkeypatch, validate_status=status)
    response = c.post(f'/builder/sessions/{sid}/rag-profiles', headers=h, json=payload(doc, 'neural_generation'))
    assert response.status_code == status
    assert reads == [('POST', '/v1/builder/rag/profiles'), ('POST', '/v1/rag/validate')]
    assert c.get('/agents', headers=h).json() == []


def test_only_new_read_only_profile_path_aligns_both_verification_deadlines(c, monkeypatch):
    h, sid, doc, _ = setup(c, monkeypatch)
    original = httpx.AsyncClient
    deadlines = []
    def observed_client(*args, **kwargs):
        deadlines.append(kwargs['timeout'])
        return original(*args, **kwargs)
    monkeypatch.setattr(bridge.httpx, 'AsyncClient', observed_client)
    response = c.post(f'/builder/sessions/{sid}/rag-profiles', headers=h, json=payload(doc, 'neural_generation'))
    assert response.status_code == 200, response.text
    assert deadlines == [75, 75]
