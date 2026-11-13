"""Full message document selection and actionable failure, no native inference."""
import json
from uuid import uuid4

import httpx
from fastapi import HTTPException

from console_api import builder_conversation as conversation
from console_api.builder_contracts import payload_digest


def prepare(c, monkeypatch):
    headers = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN',
               'X-Console-Tenant': uuid4().hex, 'X-AI-User-Token': 'synthetic'}
    sid = c.post('/builder/sessions', headers=headers,
                 json={'agent_id': 'document-selection', 'version': '1'}).json()['session']['id']
    async def identity(*args):
        return 'human:alice'
    monkeypatch.setattr(conversation.catalog, '_identity', identity)
    monkeypatch.setenv('BUILDER_PLANNING_RAG_CONTEXT', '1')
    return headers, sid


def test_document_selection_and_native_message_keep_filename_after_character_1000(c, monkeypatch):
    headers, sid = prepare(c, monkeypatch)
    message = '甲' * 1950 + '请使用旧设备保修.txt'
    seen = []
    async def context(current, query, request, op, *, rag_query=None):
        assert current == sid and query == message[:1000]
        assert rag_query == message and '旧设备保修.txt' in rag_query
        caps = {'protocol': 'builder-planning-context-v1', 'query': query,
                **{k: {'status': 'unsupported', 'items': []} for k in ('tools', 'skills', 'resources', 'models')},
                'complete': False, 'selection_is_authorization': False}
        caps['context_digest'] = payload_digest(caps)
        return {'baseline_digest': payload_digest(None), 'capabilities': caps, 'failures': {}}
    def planner(request):
        seen.append(json.loads(request.content))
        return httpx.Response(503, json={'detail': {'code': 'BUILDER_MODEL_UNAVAILABLE'}})
    monkeypatch.setattr(conversation.builder_planning_context, 'build_context', context)
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(planner))
    reply = c.post(f'/builder/sessions/{sid}/conversation', headers=headers,
                   json={'request_id': 'full-document-query', 'message': message, 'expected_revision': 0})
    assert reply.status_code == 200, reply.text
    assert len(seen) == 1 and seen[0]['message'] == message
    assert reply.json()['turn']['state'] == 'failed'
    assert c.get('/agents', headers=headers).json() == []


def test_ambiguous_documents_have_fixed_actionable_receipt_without_calling_planner(c, monkeypatch):
    headers, sid = prepare(c, monkeypatch)
    calls = []
    async def context(*args, **kwargs):
        raise HTTPException(409, {'code': 'BUILDER_RAG_DOCUMENT_AMBIGUOUS'})
    def planner(request):
        calls.append(request)
        raise AssertionError('ambiguous source must not invoke the planner')
    monkeypatch.setattr(conversation.builder_planning_context, 'build_context', context)
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(planner))
    body = {'request_id': 'ambiguous-documents', 'message': '使用a.txt和b.txt', 'expected_revision': 0}
    reply = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body)
    assert reply.status_code == 200, reply.text
    turn = reply.json()['turn']
    assert turn['state'] == 'failed'
    assert turn['result']['failure_code'] == 'BUILDER_RAG_DOCUMENT_AMBIGUOUS'
    assert '一个完整文件名' in turn['result']['reason']
    assert not calls and c.get('/agents', headers=headers).json() == []
    assert c.get(f'/builder/sessions/{sid}', headers=headers).json()['actions'] == []
    replay = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body)
    assert replay.json()['replayed'] is True and replay.json()['turn'] == turn
    assert not calls


def test_malformed_local_error_code_stays_failed_without_model_or_private_details(c, monkeypatch):
    headers, sid = prepare(c, monkeypatch)
    async def context(*args, **kwargs):
        raise HTTPException(409, {'code': ['BUILDER_RAG_DOCUMENT_AMBIGUOUS'], 'message': 'private-marker'})
    monkeypatch.setattr(conversation.builder_planning_context, 'build_context', context)
    reply = c.post(f'/builder/sessions/{sid}/conversation', headers=headers,
                   json={'request_id': 'malformed-local-code', 'message': '文档选择', 'expected_revision': 0})
    assert reply.status_code == 200, reply.text
    assert reply.json()['turn']['state'] == 'failed'
    assert reply.json()['turn']['result']['failure_code'] == 'BUILDER_PLAN_UNAVAILABLE'
    assert 'private-marker' not in reply.text
