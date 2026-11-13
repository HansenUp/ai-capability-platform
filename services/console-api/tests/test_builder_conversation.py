from uuid import uuid4
import httpx
import json
import pytest
from ai_contract.builder_context_transport import HEADER, verify_context_header
from console_api.builder_contracts import payload_digest
from console_api import builder_conversation as conversation


async def trusted_context(sid, query, request, op):
    caps = {"protocol": "builder-planning-context-v1", "query": query,
            **{k: {"status": "unsupported", "items": []} for k in ("tools", "skills", "resources", "models")},
            "complete": False, "selection_is_authorization": False}
    caps["context_digest"] = payload_digest(caps)
    return {"baseline_digest": payload_digest(None), "capabilities": caps, "failures": {}}


def test_planner_unavailable_never_creates_draft_and_replays_receipt(c, monkeypatch):
    h = {"X-Console-User":"alice", "X-Console-Role":"ADMIN", "X-Console-Tenant":uuid4().hex,
         "X-AI-User-Token":"synthetic-token"}
    created=c.post('/builder/sessions',headers=h,json={"agent_id":"draft","version":"1"}).json()['session']
    sid=created['id']
    async def identity(*args): return 'human:alice'
    monkeypatch.setattr(conversation.catalog,'_identity',identity)
    monkeypatch.setattr(conversation.builder_planning_context,'build_context',trusted_context)
    monkeypatch.setattr(conversation,'_transport',httpx.MockTransport(lambda r:httpx.Response(503,json={})))
    body={"request_id":"one","message":"创建天气助手","expected_revision":0}
    result=c.post(f'/builder/sessions/{sid}/conversation',headers=h,json=body)
    assert result.status_code==200,result.text
    assert result.json()['turn']['state']=='failed'
    # Server-owned provenance is frozen at original creation, not backfilled
    # from a later current session or from the public history display.
    scope = result.json()['turn']['input']['source_scope']
    assert scope == {'tenant_id': h['X-Console-Tenant'], 'user_id': 'alice',
                     'session_id': sid, 'agent_id': 'draft', 'version': '1',
                     'session_revision': created['revision'] + 1, 'agent_revision': 0,
                     'baseline_digest': payload_digest(None)}
    replay=c.post(f'/builder/sessions/{sid}/conversation',headers=h,json=body)
    assert replay.json()['replayed'] is True
    assert c.get('/agents',headers=h).json()==[]
    assert c.post(f'/builder/sessions/{sid}/conversation',headers=h,json=body|{'message':'other'}).status_code==409


def test_conversation_never_elevates_user(c):
    h={'X-Console-Role':'USER'}
    assert c.get('/builder/sessions/missing/conversation',headers=h).status_code==403


def test_proposal_from_planner_stays_pending_and_never_saves(c, monkeypatch):
    h = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": uuid4().hex,
         "X-AI-User-Token": "synthetic"}
    sid = c.post('/builder/sessions', headers=h, json={"agent_id": "draft", "version": "1"}).json()['session']['id']
    async def identity(*args):
        return 'human:alice'
    monkeypatch.setattr(conversation.catalog, '_identity', identity)
    monkeypatch.setattr(conversation.builder_planning_context, 'build_context', trusted_context)
    reply = {"protocol": "builder-plan-v1", "decision": "propose", "question": None,
             "draft": {"system_prompt": "Weather", "model_alias": "default-chat", "harness": None, "config": {}},
             "evidence": {}}
    def planner_reply(r):
        claims = verify_context_header(r.headers.get(HEADER), json.loads(r.content),
                                       tenant=h["X-Console-Tenant"], subject="human:alice")
        assert claims["session_id"] == sid
        return httpx.Response(200, json={**reply, "evidence": {
            "tenant_id": h["X-Console-Tenant"], "subject": "human:alice", "scope_id": "a" * 64,
            "input_digest": payload_digest(json.loads(r.content)), "fresh_inference": True,
            "executes_actions": False, "postprocessing_repair": False,
            "context_origin": "console_signed_snapshot", "context_session_id": sid}})
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(planner_reply))
    response = c.post(f'/builder/sessions/{sid}/conversation', headers=h,
                      json={"request_id": "plan", "message": "Weather helper", "expected_revision": 0})
    assert response.status_code == 200, response.text
    turn = response.json()['turn']
    assert turn['state'] == 'completed'
    assert turn['input']['managed_agent']['self_approval_allowed'] is False
    action = c.get(f'/builder/sessions/{sid}', headers=h).json()['actions'][0]
    assert action['id'] == turn['result']['proposal_action_id'] and action['state'] == 'pending'
    assert c.get('/agents', headers=h).json() == []


def test_large_historical_proposal_does_not_overflow_next_planner_message(c, monkeypatch):
    h = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": uuid4().hex,
         "X-AI-User-Token": "synthetic"}
    sid = c.post('/builder/sessions', headers=h, json={"agent_id": "history", "version": "1"}).json()['session']['id']
    async def identity(*args):
        return 'human:alice'
    monkeypatch.setattr(conversation.catalog, '_identity', identity)
    monkeypatch.setattr(conversation.builder_planning_context, 'build_context', trusted_context)
    seen = []
    def planner_reply(request):
        body = json.loads(request.content)
        seen.append(body)
        if len(seen) == 1:
            plan = {"decision": "propose", "question": None, "draft": {
                "system_prompt": "Weather", "model_alias": "default-chat", "harness": None,
                "config": {"x_extension": "x" * 2200}}}
        else:
            assert all(len(message['content']) <= 2000 for message in body['history'])
            assert 'x_extension' not in body['history'][1]['content']
            assert body['history'][0]['content'] == 'Original request'
            plan = {"decision": "clarify", "question": "Which purpose?", "draft": None}
        return httpx.Response(200, json={"protocol": "builder-plan-v1", **plan, "evidence": {
            "tenant_id": h["X-Console-Tenant"], "subject": "human:alice", "scope_id": "a" * 64,
            "input_digest": payload_digest(body), "fresh_inference": True,
            "executes_actions": False, "postprocessing_repair": False,
            "context_origin": "console_signed_snapshot", "context_session_id": sid}})
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(planner_reply))
    first = c.post(f'/builder/sessions/{sid}/conversation', headers=h,
                   json={"request_id": "first", "message": "Original request", "expected_revision": 0})
    assert first.json()['turn']['state'] == 'completed', first.text
    action = first.json()['turn']['result']['proposal_action_id']
    assert c.post(f'/builder/sessions/{sid}/actions/{action}/cancel', headers=h).status_code == 200
    second = c.post(f'/builder/sessions/{sid}/conversation', headers=h,
                    json={"request_id": "second", "message": "Another purpose", "expected_revision": 0})
    assert second.json()['turn']['state'] == 'completed', second.text
    assert len(seen) == 2


@pytest.mark.parametrize('budget', ['0', '-1', '301', 'nan', '130.0'])
def test_invalid_rpc_budget_is_durable_failure_without_dispatch(c, monkeypatch, budget):
    h = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": uuid4().hex,
         "X-AI-User-Token": "synthetic"}
    sid = c.post('/builder/sessions', headers=h, json={"agent_id": "budget", "version": "1"}).json()['session']['id']
    async def identity(*args):
        return 'human:alice'
    def forbidden(request):
        raise AssertionError('invalid server budget must not dispatch inference')
    monkeypatch.setattr(conversation.catalog, '_identity', identity)
    monkeypatch.setattr(conversation.builder_planning_context, 'build_context', trusted_context)
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(forbidden))
    monkeypatch.setenv('BUILDER_PLANNER_RPC_TIMEOUT_SECONDS', budget)
    body = {"request_id": "budget", "message": "Weather helper", "expected_revision": 0}
    result = c.post(f'/builder/sessions/{sid}/conversation', headers=h, json=body)
    assert result.json()['turn']['state'] == 'failed', result.text
    replay = c.post(f'/builder/sessions/{sid}/conversation', headers=h, json=body)
    assert replay.json()['replayed'] is True
    assert c.get('/agents', headers=h).json() == []
