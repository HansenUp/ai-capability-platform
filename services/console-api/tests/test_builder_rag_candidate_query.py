import json
from urllib.parse import urlencode

import httpx
import pytest
from test_builder_planning_context import setup as planning_setup
from test_builder_rag_candidates import setup as candidate_setup

from console_api import builder_conversation as conversation
from console_api import builder_rag_candidates as bridge


def test_query_is_exact_original_text_and_no_target_or_identity_override(c, monkeypatch):
    h, sid, request, _, value = candidate_setup(c, monkeypatch)
    query = '  请使用public-exhibit.txt，保留人设：只讲公开展览。  '
    calls = []
    def remote(req):
        calls.append((req.method, list(req.url.params.multi_items())))
        assert req.headers['authorization'] == 'Bearer synthetic-current-user'
        return httpx.Response(200, json=value)
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(remote))
    before = c.get('/builder/sessions', headers=h).json()
    reply = request(query='?' + urlencode({'query': query}))
    assert reply.status_code == 200, reply.text
    data = reply.json()
    assert data['session_id'] == sid and data['tenant_id'] == h['X-Console-Tenant']
    assert data['document']['filename'] == 'public-exhibit.txt'
    assert calls == [('GET', [('query', query)])]
    assert c.get('/builder/sessions', headers=h).json() == before
    assert c.get('/agents', headers=h).json() == []


@pytest.mark.parametrize('query,status', [('query=', 422), ('query=++', 422),
    ('query=a&query=b', 400), ('query=' + 'a' * 2001, 422),
    ('query=source.txt&tenant_id=other', 400), ('query=source.txt&actor=admin', 400),
    ('query=source.txt&document_id=other', 400)])
def test_invalid_queries_fail_before_source_rpc(c, monkeypatch, query, status):
    _, _, request, calls, _ = candidate_setup(c, monkeypatch)
    reply = request(query='?' + query)
    assert reply.status_code == status and calls == []
    assert reply.headers['cache-control'] == 'no-store'


@pytest.mark.parametrize('status', [401, 403, 404, 409])
def test_query_denial_or_ambiguous_selection_is_not_empty_success(c, monkeypatch, status):
    _, _, request, _, _ = candidate_setup(c, monkeypatch)
    calls = []
    def remote(req):
        calls.append(1)
        return httpx.Response(status, json={'detail': {'code': 'RAG_CANDIDATES_AMBIGUOUS'}})
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(remote))
    reply = request(query='?query=source.txt')
    assert reply.status_code == status and calls == [1]
    assert 'profile_ref' not in reply.text and 'document' not in reply.json()
    if status == 409:
        assert reply.json() == {'detail': {'code': 'BUILDER_RAG_DOCUMENT_AMBIGUOUS'}}


@pytest.mark.parametrize('raw', [
    b'{"detail":{"code":"RAG_CANDIDATES_AMBIGUOUS","message":"PRIVATE"}}',
    b'{"detail":{"code":"RAG_CANDIDATES_AMBIGUOUS"},"action":"PRIVATE"}',
    b'{"detail":{"code":"OTHER_ERROR"}}', b'not JSON PRIVATE',
    b'{"detail":{"code":"OTHER_ERROR","code":"RAG_CANDIDATES_AMBIGUOUS"}}',
    b'{"detail":{"code":"RAG_CANDIDATES_AMBIGUOUS"},"detail":{"code":"RAG_CANDIDATES_AMBIGUOUS"}}',
    b' ' * 513 + b'{"detail":{"code":"RAG_CANDIDATES_AMBIGUOUS"}}',
])
def test_ambiguity_mapping_rejects_extra_duplicate_unbounded_or_unknown_source_errors(c, monkeypatch, raw):
    _, _, request, _, _ = candidate_setup(c, monkeypatch)
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(lambda req: httpx.Response(409, content=raw)))
    reply = request(query='?query=source.txt')
    assert reply.status_code == 409
    assert type(reply.json()['detail']) is str
    assert 'PRIVATE' not in reply.text and 'BUILDER_RAG_DOCUMENT_AMBIGUOUS' not in reply.text


def test_planning_context_passes_original_query_once_without_changing_flagoff(c, monkeypatch):
    h, sid = planning_setup(c, monkeypatch)
    query = '使用既有public-exhibit.txt的关键词模板'
    calls = []
    async def source(actual_sid, request, op, actual_query):
        assert actual_sid == sid and not request.query_params
        assert op.user == 'alice' and op.tenant == h['X-Console-Tenant']
        calls.append(actual_query)
        return {'protocol': 'builder-session-rag-candidate-profiles-v1', 'session_id': sid,
                'tenant_id': op.tenant, 'user_id': op.user, 'agent_id': 'new', 'version': '1',
                'document': None, 'items': [], 'unavailable': [
                    {'mode': mode, 'code': 'RAG_DOCUMENT_UNAVAILABLE'} for mode in sorted(bridge.MODES)],
                'available': False, 'complete': False, 'selection_is_authorization': False}
    monkeypatch.setattr(bridge, 'build_candidates', source)
    monkeypatch.setenv('BUILDER_PLANNING_RAG_CONTEXT', '1')
    monkeypatch.setenv('RUNTIME_BUILDER_PLANNING_POLICY', 'builder-declarative-intent-v6')
    path = f'/builder/sessions/{sid}/planning-context?' + urlencode({'query': query})
    reply = c.get(path, headers=h)
    assert reply.status_code == 200, reply.text
    assert calls == [query]
    assert reply.json()['capabilities']['query'] == query
    assert reply.json()['capabilities']['rag_profiles']['status'] == 'no_verified_matches'
    monkeypatch.setenv('BUILDER_PLANNING_RAG_CONTEXT', '0')
    reply = c.get(path, headers=h)
    assert reply.status_code == 200 and 'rag_profiles' not in reply.json()['capabilities']
    assert calls == [query]


def test_full_2000_message_suffix_reaches_rag_and_planner_without_changing_old_tool_query(c, monkeypatch):
    h, sid = planning_setup(c, monkeypatch)
    prefix = '公开合成说明。' * 200
    message = (prefix + 'x' * 1900)[:1900] + ' 使用existing-older-file.txt。'
    message += '。' * (2000 - len(message))
    assert len(message) == 2000 and 'existing-older-file.txt' not in message[:1000]
    monkeypatch.setenv('BUILDER_PLANNING_RAG_CONTEXT', '1')
    monkeypatch.setenv('RUNTIME_BUILDER_PLANNING_POLICY', 'builder-declarative-intent-v6')
    async def identity(*args):
        return 'human:alice'
    monkeypatch.setattr(bridge.profiles, '_identity', identity)
    rag_queries, planner_messages = [], []
    value = {'protocol': 'builder-rag-candidate-profiles-v1', 'document': None, 'items': [],
             'unavailable': [{'mode': mode, 'code': 'RAG_DOCUMENT_UNAVAILABLE'} for mode in sorted(bridge.MODES)],
             'complete': False, 'selection_is_authorization': False,
             'evidence': {'scope_id': 'a' * 64, 'tenant_id': h['X-Console-Tenant'], 'subject': 'human:alice',
                          'checks': {}, 'local_synthetic_only': True, 'executes_actions': False, 'context_is_authorization': False}}
    def rag_reply(request):
        rag_queries.append(request.url.params['query'])
        return httpx.Response(200, json=value)
    def planner_reply(request):
        body = json.loads(request.content)
        planner_messages.append(body['message'])
        assert body['capabilities']['query'] == message[:1000]
        assert body['capabilities']['protocol'] == 'builder-planning-context-v2'
        return httpx.Response(503, json={})  # No inference or proposal adoption.
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(rag_reply))
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(planner_reply))
    reply = c.post(f'/builder/sessions/{sid}/conversation', headers=h, json={
        'request_id': 'full-message-rag-query', 'message': message, 'expected_revision': 0})
    assert reply.status_code == 200, reply.text
    assert reply.json()['turn']['state'] == 'failed'
    assert rag_queries == [message] and planner_messages == [message]
    assert c.get('/agents', headers=h).json() == []
