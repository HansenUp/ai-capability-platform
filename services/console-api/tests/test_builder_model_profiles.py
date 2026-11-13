from uuid import uuid4

import httpx
import pytest

from console_api import builder_model_profiles as bridge


def setup(c, monkeypatch, change=None):
    h = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': uuid4().hex,
         'X-AI-User-Token': 'synthetic'}
    sid = c.post('/builder/sessions', headers=h, json={'agent_id': 'new', 'version': '1'}).json()['session']['id']
    async def identity(*args):
        return 'human:alice'
    monkeypatch.setattr(bridge, '_identity', identity)
    data = {'protocol': 'builder-model-profiles-v1', 'tenant_id': h['X-Console-Tenant'], 'subject': 'human:alice',
            'available': True, 'metadata': {'model_id': 'local', 'revision': 'b' * 40, 'manifest_digest': 'a' * 64},
            'profiles': [{'profile_id': 'local-standalone-generation-v1', 'model_alias': 'local-qwen', 'harness': 'mock',
                          'config': {'data_class': 'public', 'tools': [], 'local_generation': {
                              'policy': 'locked-local-chat-v1', 'model_digest': 'a' * 64}}}]}
    if change:
        change(data)
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(lambda r: httpx.Response(200, json=data)))
    return h, sid


def test_new_target_can_read_verified_template_without_creating_agent(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    response = c.get(f'/builder/sessions/{sid}/model-profiles', headers=h)
    assert response.status_code == 200, response.text
    assert response.json()['profiles'][0]['config']['tools'] == []
    assert c.get('/agents', headers=h).json() == []


@pytest.mark.parametrize('mutation', ['digest', 'tools', 'identity'])
def test_wrong_profile_digest_tool_mix_or_identity_never_becomes_selectable(c, monkeypatch, mutation):
    def change(data):
        if mutation == 'identity':
            data['subject'] = 'human:bob'
        elif mutation == 'tools':
            data['profiles'][0]['config']['tools'] = ['unsafe']
        else:
            data['profiles'][0]['config']['local_generation']['model_digest'] = 'c' * 64
    h, sid = setup(c, monkeypatch, change)
    assert c.get(f'/builder/sessions/{sid}/model-profiles', headers=h).status_code == 502
