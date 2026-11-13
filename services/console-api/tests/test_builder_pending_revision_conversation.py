"""Console HTTP integration with a mocked planner, not native-model evidence."""
import json
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from ai_contract.builder_context_transport import HEADER, verify_context_header
from console_api import builder_conversation as conversation
from console_api import builder_pending_revisions as revisions
from console_api.builder_contracts import payload_digest


def prepare(c, monkeypatch):
    headers = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN',
               'X-Console-Tenant': uuid4().hex, 'X-AI-User-Token': 'synthetic'}
    sid = c.post('/builder/sessions', headers=headers,
                 json={'agent_id': 'pending-revision', 'version': '1'}).json()['session']['id']
    draft = {'system_prompt': 'Unconfirmed original', 'model_alias': 'default-chat', 'harness': None,
             'config': {'x_opaque': {'retain': True, 'count': 7, 'nullable': None}}}
    response = c.post(f'/builder/sessions/{sid}/proposals', headers=headers,
                      json={'request_id': 'initial-pending', 'expected_revision': 0, 'draft': draft})
    assert response.status_code == 201, response.text
    action = response.json()['action']
    async def identity(*args):
        return 'human:alice'
    async def context(current, query, request, op, **kwargs):
        assert current == sid
        caps = {'protocol': 'builder-planning-context-v1', 'query': query,
                **{key: {'status': 'unsupported', 'items': []} for key in ('tools', 'skills', 'resources', 'models')},
                'complete': False, 'selection_is_authorization': False}
        caps['context_digest'] = payload_digest(caps)
        return {'baseline_digest': payload_digest(None), 'capabilities': caps, 'failures': {}}
    monkeypatch.setattr(conversation.catalog, '_identity', identity)
    monkeypatch.setattr(conversation.builder_planning_context, 'build_context', context)
    body = {'request_id': 'revise-once', 'message': '仅把人设改为已核对的新值，其他字段和完整配置保留',
            'expected_revision': 0, 'revise_proposal_id': action['id'],
            'revise_proposal_digest': action['payload_digest']}
    return headers, sid, draft, action, body


def install_planner(c, monkeypatch, headers, sid, original, *, during=None, decision='propose'):
    calls = []
    replacement = {**original, 'system_prompt': '已核对的新值'}
    async def planner(request):
        body = json.loads(request.content)
        calls.append(body)
        assert body['baseline'] == original
        claims = verify_context_header(request.headers.get(HEADER), body,
                                       tenant=headers['X-Console-Tenant'], subject='human:alice')
        assert claims['session_id'] == sid
        if during:
            await during()
        return httpx.Response(200, json={'protocol': 'builder-plan-v1', 'decision': decision,
            'question': '还需核对哪一项？' if decision == 'clarify' else None,
            'draft': replacement if decision == 'propose' else None,
            'evidence': {'tenant_id': headers['X-Console-Tenant'], 'subject': 'human:alice',
                'scope_id': 'a' * 64, 'input_digest': payload_digest(body), 'fresh_inference': True,
                'executes_actions': False, 'postprocessing_repair': False,
                'context_origin': 'console_signed_snapshot', 'context_session_id': sid}})
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(planner))
    return calls, replacement


def test_pending_snapshot_is_signed_replaced_atomically_and_only_new_action_can_save(c, monkeypatch):
    headers, sid, original, old, body = prepare(c, monkeypatch)
    async def during():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=c.app), base_url='http://console') as client:
            blocked = await client.post(f'/builder/sessions/{sid}/actions/{old["id"]}/confirm',
                                        headers=headers, json={'payload_digest': old['payload_digest']})
            assert blocked.status_code == 409, blocked.text
    calls, replacement = install_planner(c, monkeypatch, headers, sid, original, during=during)
    response = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body)
    assert response.status_code == 200, response.text
    turn = response.json()['turn']
    assert turn['state'] == 'completed' and turn['input']['baseline'] is None
    assert turn['input']['proposal_basis']['action_id'] == old['id']
    assert turn['input']['planner_input']['baseline'] == original
    detail = c.get(f'/builder/sessions/{sid}', headers=headers).json()
    actions = {action['id']: action for action in detail['actions']}
    new_id = turn['result']['proposal_action_id']
    assert detail['session']['pending_action_id'] == new_id != old['id']
    assert actions[old['id']]['state'] == 'cancelled'
    assert actions[old['id']]['result']['replaced_by_action_id'] == new_id
    assert actions[new_id]['payload']['call']['arguments'] == replacement
    assert c.get('/agents', headers=headers).json() == []
    assert c.post(f'/builder/sessions/{sid}/actions/{old["id"]}/confirm', headers=headers,
                  json={'payload_digest': old['payload_digest']}).status_code == 409
    saved = c.post(f'/builder/sessions/{sid}/actions/{new_id}/confirm', headers=headers,
                   json={'payload_digest': actions[new_id]['payload_digest']})
    assert saved.status_code == 200, saved.text
    actual = c.get('/agents', headers=headers).json()[0]
    assert actual['revision'] == 1
    assert {key: actual[key] for key in replacement} == replacement
    replay = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body)
    assert replay.json()['replayed'] is True and len(calls) == 1
    assert len(c.get(f'/builder/sessions/{sid}', headers=headers).json()['actions']) == 2


def test_failed_replacement_rolls_back_old_pointer_and_new_action_then_records_failure(c, monkeypatch):
    headers, sid, original, old, body = prepare(c, monkeypatch)
    calls, _ = install_planner(c, monkeypatch, headers, sid, original)
    create = revisions.sessions.create_proposal
    async def fail_after_flush(*args, **kwargs):
        await create(*args, **kwargs)
        raise HTTPException(409, 'injected after new action flush')
    monkeypatch.setattr(revisions.sessions, 'create_proposal', fail_after_flush)
    response = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body)
    assert response.status_code == 200, response.text
    assert response.json()['turn']['state'] == 'failed'
    assert response.json()['turn']['result']['failure_code'] == 'BUILDER_PENDING_PROPOSAL_CHANGED'
    current = c.get(f'/builder/sessions/{sid}', headers=headers).json()
    assert current['session']['pending_action_id'] == old['id']
    assert len(current['actions']) == 1 and current['actions'][0]['state'] == 'pending'
    assert current['actions'][0]['payload_digest'] == old['payload_digest']
    assert c.get('/agents', headers=headers).json() == []
    assert c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body).json()['replayed'] is True
    assert len(calls) == 1


def test_human_cancellation_during_planning_is_not_undone_by_late_model_reply(c, monkeypatch):
    headers, sid, original, old, body = prepare(c, monkeypatch)
    async def during():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=c.app), base_url='http://console') as client:
            cancelled = await client.post(f'/builder/sessions/{sid}/actions/{old["id"]}/cancel', headers=headers)
            assert cancelled.status_code == 200, cancelled.text
    install_planner(c, monkeypatch, headers, sid, original, during=during)
    response = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body)
    assert response.status_code == 200 and response.json()['turn']['state'] == 'failed'
    detail = c.get(f'/builder/sessions/{sid}', headers=headers).json()
    assert detail['session']['pending_action_id'] is None
    assert len(detail['actions']) == 1 and detail['actions'][0]['state'] == 'cancelled'
    assert c.get('/agents', headers=headers).json() == []


def test_clarification_keeps_the_exact_unconfirmed_proposal(c, monkeypatch):
    headers, sid, original, old, body = prepare(c, monkeypatch)
    install_planner(c, monkeypatch, headers, sid, original, decision='clarify')
    response = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body)
    assert response.status_code == 200 and response.json()['turn']['result']['decision'] == 'clarify'
    detail = c.get(f'/builder/sessions/{sid}', headers=headers).json()
    assert detail['session']['pending_action_id'] == old['id']
    assert detail['actions'] == [old]
    assert c.get('/agents', headers=headers).json() == []


@pytest.mark.parametrize('fields', [ {'revise_proposal_id': 'a' * 32},
    {'revise_proposal_digest': 'b' * 64}, {'revise_proposal_id': None, 'revise_proposal_digest': None},
    {'revise_proposal_id': True, 'revise_proposal_digest': 'b' * 64}])
def test_revision_mode_requires_an_exact_nonnull_pair(c, monkeypatch, fields):
    headers, sid, _, old, body = prepare(c, monkeypatch)
    basic = {key: body[key] for key in ('request_id', 'message', 'expected_revision')}
    response = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=basic | fields)
    assert response.status_code == 422
    detail = c.get(f'/builder/sessions/{sid}', headers=headers).json()
    assert detail['session']['pending_action_id'] == old['id'] and detail['actions'] == [old]
