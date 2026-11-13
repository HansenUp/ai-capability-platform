"""A planner response is private, current-request evidence, never generic JSON."""
import json
from uuid import uuid4

import httpx
import pytest

from console_api import builder_conversation as conversation
from console_api.builder_contracts import payload_digest


@pytest.mark.parametrize('corrupt', ['tenant_id', 'subject', 'input_digest', 'scope_id', 'context_origin', 'context_session_id'])
def test_foreign_or_old_planner_result_never_becomes_a_proposal_or_visible_text(c, monkeypatch, corrupt):
    tenant = 'planner-binding-' + uuid4().hex
    headers = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': tenant,
               'X-AI-User-Token': 'synthetic-terminal-token'}
    sid = c.post('/builder/sessions', headers=headers, json={'agent_id': 'target', 'version': '1'}).json()['session']['id']

    async def identity(*args):
        return 'human:alice'

    async def current_context(sid, query, request, op):
        caps = {'protocol': 'builder-planning-context-v1', 'query': query,
                **{k: {'status': 'unsupported', 'items': []} for k in ('tools', 'skills', 'resources', 'models')},
                'complete': False, 'selection_is_authorization': False}
        caps['context_digest'] = payload_digest(caps)
        return {'baseline_digest': payload_digest(None), 'capabilities': caps, 'failures': {}}

    def response(request):
        evidence = {'tenant_id': tenant, 'subject': 'human:alice', 'scope_id': 'a' * 64,
                    'input_digest': payload_digest(json.loads(request.content)), 'fresh_inference': True,
                    'executes_actions': False, 'postprocessing_repair': False,
                    'context_origin': 'console_signed_snapshot', 'context_session_id': sid}
        evidence[corrupt] = 'foreign' if corrupt != 'input_digest' else '0' * 64
        return httpx.Response(200, json={'protocol': 'builder-plan-v1', 'decision': 'propose', 'question': None,
            'draft': {'system_prompt': 'FOREIGN_PRIVATE_PERSONA', 'model_alias': 'default-chat', 'harness': None, 'config': {}},
            'evidence': evidence})

    monkeypatch.setattr(conversation.catalog, '_identity', identity)
    monkeypatch.setattr(conversation.builder_planning_context, 'build_context', current_context)
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(response))
    result = c.post(f'/builder/sessions/{sid}/conversation', headers=headers,
                    json={'request_id': 'one', 'message': 'Create a weather helper', 'expected_revision': 0})
    assert result.status_code == 200, result.text
    assert result.json()['turn']['state'] == 'failed'
    assert 'FOREIGN_PRIVATE_PERSONA' not in result.text
    assert c.get(f'/builder/sessions/{sid}', headers=headers).json()['actions'] == []
    assert c.get('/agents', headers=headers).json() == []
    history = c.get(f'/builder/sessions/{sid}/conversation', headers=headers)
    assert 'FOREIGN_PRIVATE_PERSONA' not in history.text
