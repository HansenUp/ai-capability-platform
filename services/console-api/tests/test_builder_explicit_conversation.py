"""HTTP integration of user commands; catalogs mocked, planner forbidden."""
from uuid import uuid4

import httpx
from fastapi import HTTPException
from test_builder_explicit_plans import setup as compiler_setup

from console_api import builder_conversation as conversation
from console_api import builder_conversation_start as starts
from console_api import builder_explicit_plans as plans


def setup(c, monkeypatch):
    headers, sid, _, metadata_calls, raw, _ = compiler_setup(c, monkeypatch)
    async def identity(token, op):
        if token != headers['X-AI-User-Token'] or op.user != 'alice' or op.tenant != headers['X-Console-Tenant']:
            raise HTTPException(403, 'current human mismatch')
        return 'human:alice'
    monkeypatch.setattr(conversation.catalog, '_identity', identity)
    monkeypatch.setattr(starts, '_identity', identity)
    monkeypatch.setattr(plans, '_identity', identity)
    async def forbidden_context(*args, **kwargs):
        raise AssertionError('precise commands must not call the planning catalog/model path')
    def forbidden_model(request):
        raise AssertionError('precise commands must not call the planning LLM')
    monkeypatch.setattr(conversation.builder_planning_context, 'build_context', forbidden_context)
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(forbidden_model))
    return headers, sid, metadata_calls, raw


def assert_precise(turn):
    assert turn['state'] == 'completed' and turn['result']['decision'] == 'propose'
    assert 'planner_input' not in turn['input']
    evidence = turn['result']['evidence']
    assert evidence['protocol'] == 'builder-explicit-user-command-v1'
    assert evidence['model_call_scope'] == 'planning_llm'
    for field in ('native_model_called', 'planning_model_called', 'fresh_inference',
                  'native_schema_sampling', 'postprocessing_repair', 'executes_actions'):
        assert evidence[field] is False
    assert not {'model_intent', 'model_operations', 'model_manifest_digest'} & evidence.keys()
    return turn['result']['proposal_action_id']


def test_explicit_fields_replace_pending_then_human_saves_without_planning_model(c, monkeypatch):
    headers, sid, metadata_calls, _ = setup(c, monkeypatch)
    first_body = {'request_id': 'set-persona', 'message': '/set system_prompt "精确人设Y"', 'expected_revision': 0}
    first = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=first_body)
    assert first.status_code == 200, first.text
    old_id = assert_precise(first.json()['turn'])
    detail = c.get(f'/builder/sessions/{sid}', headers=headers).json()
    old = next(a for a in detail['actions'] if a['id'] == old_id)
    second_body = {'request_id': 'merge-config', 'message': '/merge config {"opaque":{"retain":true,"count":7,"nullable":null}}',
                   'expected_revision': 0, 'revise_proposal_id': old_id, 'revise_proposal_digest': old['payload_digest']}
    second = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=second_body)
    assert second.status_code == 200, second.text
    new_id = assert_precise(second.json()['turn'])
    assert new_id != old_id and c.get('/agents', headers=headers).json() == []
    detail = c.get(f'/builder/sessions/{sid}', headers=headers).json()
    actions = {a['id']: a for a in detail['actions']}
    assert actions[old_id]['state'] == 'cancelled'
    assert actions[new_id]['payload']['call']['arguments']['system_prompt'] == '精确人设Y'
    expected = {'opaque': {'retain': True, 'count': 7, 'nullable': None}}
    assert actions[new_id]['payload']['call']['arguments']['config'] == expected
    saved = c.post(f'/builder/sessions/{sid}/actions/{new_id}/confirm', headers=headers,
                   json={'payload_digest': actions[new_id]['payload_digest']})
    assert saved.status_code == 200, saved.text
    agent = c.get('/agents', headers=headers).json()[0]
    assert agent['revision'] == 1 and agent['config'] == expected and agent['system_prompt'] == '精确人设Y'
    assert c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=second_body).json()['replayed'] is True
    assert metadata_calls == []


def test_direct_start_creates_only_verified_rag_pending_with_explicit_nonmodel_origin(c, monkeypatch):
    headers, _, metadata_calls, raw = setup(c, monkeypatch)
    request = {'request_id': str(uuid4()), 'message': '/create rag "public-exhibit.txt" neural_generation'}
    response = c.post('/builder/conversation-starts', headers=headers, json=request)
    assert response.status_code == 200, response.text
    result = response.json()
    action_id = assert_precise(result['turn'])
    desired = next(item['profile'] for item in raw['items'] if item['profile']['mode'] == 'neural_generation')
    assert result['turn']['result']['draft'] == {'system_prompt': '', **{
        key: desired[key] for key in ('model_alias', 'harness', 'config')}}
    assert result['turn']['result']['evidence']['source_verification_may_run_neural_models'] is True
    detail = c.get(f'/builder/sessions/{result["session_id"]}', headers=headers).json()
    assert detail['session']['pending_action_id'] == action_id and detail['baseline'] is None
    assert c.get('/agents', headers=headers).json() == [] and len(metadata_calls) == 1
    replay = c.post('/builder/conversation-starts', headers=headers, json=request)
    assert replay.status_code == 200 and replay.json()['session_id'] == result['session_id']
    assert len(c.get(f'/builder/sessions/{result["session_id"]}', headers=headers).json()['actions']) == 1
    assert len(metadata_calls) == 1


def test_invalid_precise_json_has_durable_fixed_failure_and_never_calls_model(c, monkeypatch):
    headers, sid, metadata_calls, _ = setup(c, monkeypatch)
    body = {'request_id': 'invalid-command', 'message': '/merge config {"x":1,"x":2}', 'expected_revision': 0}
    response = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body)
    assert response.status_code == 200, response.text
    turn = response.json()['turn']
    assert turn['state'] == 'failed' and turn['result']['failure_code'] == 'BUILDER_EXPLICIT_COMMAND_INVALID'
    assert '未调用规划模型' in turn['result']['reason']
    detail = c.get(f'/builder/sessions/{sid}', headers=headers).json()
    assert detail['actions'] == [] and detail['baseline'] is None
    assert c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body).json()['replayed'] is True
    assert metadata_calls == []


def test_template_name_mismatch_never_uses_latest_or_planning_fallback(c, monkeypatch):
    headers, sid, metadata_calls, raw = setup(c, monkeypatch)
    # Source returns a valid latest profile for a different literal file.
    def remote(request):
        metadata_calls.append(request.url.path)
        return httpx.Response(200, json=raw)
    monkeypatch.setattr(plans.builder_rag_candidates, '_transport', httpx.MockTransport(remote))
    body = {'request_id': 'missing-file', 'message': '/create rag "missing-file.txt" neural_generation', 'expected_revision': 0}
    response = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body)
    assert response.status_code == 200, response.text
    assert response.json()['turn']['state'] == 'failed'
    assert response.json()['turn']['result']['failure_code'] == 'BUILDER_EXPLICIT_TEMPLATE_UNAVAILABLE'
    assert c.get(f'/builder/sessions/{sid}', headers=headers).json()['actions'] == []
    assert c.get('/agents', headers=headers).json() == []
