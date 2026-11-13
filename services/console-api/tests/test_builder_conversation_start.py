from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
import asyncio
import threading

import httpx

import pytest
from fastapi import HTTPException

from console_api import builder_conversation_start as starts, db


def setup(monkeypatch, completed=True):
    h = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': uuid4().hex,
         'X-AI-User-Token': 'synthetic'}
    body = {'request_id': str(uuid4()), 'message': 'Create a public weather assistant.'}
    calls = []
    async def identity(*args):
        return 'human:' + args[1].user
    monkeypatch.setattr(starts, '_identity', identity)
    async def plan(sid, input, request, op):
        calls.append(sid)
        assert input.request_id == 'start-' + body['request_id'] and input.expected_revision == 0
        if not completed:
            raise HTTPException(503, 'injected gap before turn persistence')
        async with db.SessionLocal() as s:
            stamp = starts.sessions.now()
            s.add(db.BuilderConversationTurn(id=uuid4().hex, session_id=sid, tenant_id=op.tenant, user_id=op.user,
                request_id=input.request_id, input=input.model_dump(), input_digest='a' * 64,
                state='completed', result={'decision': 'clarify', 'question': 'Who will use this?'},
                created_at=stamp, updated_at=stamp))
            await s.commit()
    monkeypatch.setattr(starts.conversation, 'plan', plan)
    return h, body, calls


def test_natural_start_claims_one_intent_and_never_creates_agent(c, monkeypatch):
    h, body, calls = setup(monkeypatch)
    first = c.post('/builder/conversation-starts', headers=h, json=body)
    assert first.status_code == 200, first.text
    value = first.json()
    assert value['state'] == 'completed' and value['turn']['input']['expected_revision'] == 0
    assert value['agent_id'] == 'agent-' + value['session_id'][:32] and value['version'] == '1'
    replay = c.post('/builder/conversation-starts', headers=h, json=body)
    assert replay.json()['replayed'] is True and replay.json()['session_id'] == value['session_id']
    assert len(calls) == 1
    assert c.post('/builder/conversation-starts', headers=h, json=body | {'message': 'Different intent'}).status_code == 409
    assert c.get('/agents', headers=h).json() == []


def test_missing_initial_turn_is_unknown_and_never_automatically_replanned(c, monkeypatch):
    h, body, calls = setup(monkeypatch, completed=False)
    first = c.post('/builder/conversation-starts', headers=h, json=body)
    assert first.status_code == 200 and first.json()['state'] == 'unknown'
    assert first.json()['turn'] is None and first.json()['session_id']
    assert c.get('/builder/conversation-starts/' + body['request_id'], headers=h).json()['state'] == 'unknown'
    assert c.post('/builder/conversation-starts', headers=h, json=body).json()['state'] == 'unknown'
    assert len(calls) == 1


def test_same_uuid_other_user_has_separate_namespace_and_cannot_read_old_start(c, monkeypatch):
    h, body, _ = setup(monkeypatch)
    first = c.post('/builder/conversation-starts', headers=h, json=body).json()
    other = h | {'X-Console-User': 'bob'}
    assert c.get('/builder/conversation-starts/' + body['request_id'], headers=other).status_code == 404
    second = c.post('/builder/conversation-starts', headers=other, json=body)
    assert second.status_code == 200
    assert second.json()['session_id'] != first['session_id']
    assert second.json()['agent_id'] != first['agent_id']


def test_concurrent_start_uuid_calls_planner_only_once(c, monkeypatch):
    h, body, calls = setup(monkeypatch)
    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(lambda _: c.post('/builder/conversation-starts', headers=h, json=body), range(2)))
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    assert len(calls) == 1
    assert len({r.json()['session_id'] for r in responses}) == 1


@pytest.mark.parametrize('field,value', [('agent_id', 'forged'), ('version', '9'), ('tenant_id', 'other')])
def test_target_and_tenant_cannot_be_supplied(c, monkeypatch, field, value):
    h, body, calls = setup(monkeypatch)
    assert c.post('/builder/conversation-starts', headers=h, json=body | {field: value}).status_code == 422
    assert calls == []


def test_cancel_missing_initial_turn_creates_idempotent_cancel_receipt(c, monkeypatch):
    h, body, calls = setup(monkeypatch, completed=False)
    assert c.post('/builder/conversation-starts', headers=h, json=body).json()['state'] == 'unknown'
    path = '/builder/conversation-starts/' + body['request_id']
    cancelled = c.post(path + '/cancel', headers=h)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()['state'] == 'failed' and cancelled.json()['turn']['state'] == 'cancelled'
    assert cancelled.json()['turn']['input']['message'] == body['message']
    assert c.post(path + '/cancel', headers=h).json()['turn']['id'] == cancelled.json()['turn']['id']
    assert c.post('/builder/conversation-starts', headers=h, json=body).json()['turn']['state'] == 'cancelled'
    assert len(calls) == 1


def test_cancel_before_initial_turn_stops_late_creator_from_invoking_planner(c, monkeypatch):
    h = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': uuid4().hex,
         'X-AI-User-Token': 'synthetic'}
    body = {'request_id': str(uuid4()), 'message': 'Public assistant'}
    async def identity(*args):
        return 'human:alice'
    monkeypatch.setattr(starts, '_identity', identity)
    entered, release = threading.Event(), threading.Event()
    async def delayed_identity(*args):
        entered.set()
        assert await asyncio.to_thread(release.wait, 10), 'test did not release creator'
        return 'human:alice'
    monkeypatch.setattr(starts.conversation.catalog, '_identity', delayed_identity)
    model_calls = []
    def no_inference(request):
        model_calls.append(request.url.path)
        return httpx.Response(503, json={})
    monkeypatch.setattr(starts.conversation, '_transport', httpx.MockTransport(no_inference))
    with ThreadPoolExecutor(max_workers=1) as worker:
        future = worker.submit(lambda: c.post('/builder/conversation-starts', headers=h, json=body))
        try:
            assert entered.wait(5), 'creator did not reach pre-turn identity check'
            path = '/builder/conversation-starts/' + body['request_id']
            assert c.get(path, headers=h).json()['state'] == 'unknown'
            cancelled = c.post(path + '/cancel', headers=h)
            assert cancelled.status_code == 200, cancelled.text
            assert cancelled.json()['turn']['state'] == 'cancelled'
        finally:
            release.set()
        response = future.result(timeout=10)
    assert response.status_code == 200 and response.json()['turn']['state'] == 'cancelled'
    assert model_calls == []


def test_cancel_completed_start_only_returns_existing_result(c, monkeypatch):
    h, body, calls = setup(monkeypatch)
    completed = c.post('/builder/conversation-starts', headers=h, json=body).json()
    response = c.post('/builder/conversation-starts/' + body['request_id'] + '/cancel', headers=h)
    assert response.status_code == 200
    assert response.json()['state'] == 'completed'
    assert response.json()['turn']['id'] == completed['turn']['id']
    assert len(calls) == 1
