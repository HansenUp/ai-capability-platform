from uuid import uuid4

import pytest

from console_api import builder_debug as bridge


def setup(c):
    h = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": uuid4().hex}
    sid = c.post('/builder/sessions', headers=h, json={"agent_id": "bound", "version": "1"}).json()['session']['id']
    return h, sid


def test_prepare_derives_target_and_rejects_override(c, monkeypatch):
    h, sid = setup(c)
    seen = []
    async def prepare(body, request, op):
        seen.append(body.model_dump())
        return {"attempt_id": body.attempt_id}
    monkeypatch.setattr(bridge.debug, 'prepare', prepare)
    body = {"attempt_id": str(uuid4()), "text": "public synthetic", "expected_digest": "a" * 64,
            "execution_mode": "local_real", "mock_override": False}
    response = c.post(f'/builder/sessions/{sid}/debug/attempts', headers=h, json=body)
    assert response.status_code == 200, response.text
    assert seen[0]['agent_id'] == 'bound' and seen[0]['version'] == '1'
    assert seen[0]['execution_mode'] == 'local_real' and seen[0]['mock_override'] is False
    assert c.post(f'/builder/sessions/{sid}/debug/attempts', headers=h, json=body | {'agent_id': 'other'}).status_code == 422


@pytest.mark.parametrize('action', ['execute', 'acknowledge', 'reconcile'])
def test_foreign_target_attempt_cannot_be_used(c, monkeypatch, action):
    h, sid = setup(c)
    async def inspect(*args):
        return {"source_agent": "foreign", "source_version": "1"}
    async def forbidden(*args):
        pytest.fail('foreign attempt dispatched')
    monkeypatch.setattr(bridge.debug, 'inspect', inspect)
    monkeypatch.setattr(bridge.debug, action, forbidden)
    response = c.post(f'/builder/sessions/{sid}/debug/attempts/{uuid4()}/{action}', headers=h,
                      json={"fingerprint": "b" * 64, "revision": 1})
    assert response.status_code == 404


def test_session_owner_and_role_are_rechecked_before_attempt_lookup(c, monkeypatch):
    h, sid = setup(c)
    async def forbidden(*args):
        pytest.fail('attempt read before session authorization')
    monkeypatch.setattr(bridge.debug, 'inspect', forbidden)
    path = f'/builder/sessions/{sid}/debug/attempts/{uuid4()}'
    assert c.get(path, headers=h | {'X-Console-User': 'bob'}).status_code == 404
    assert c.get(path, headers=h | {'X-Console-Role': 'USER'}).status_code == 403


def test_active_foreign_target_is_busy_without_disclosing_attempt(c, monkeypatch):
    h, sid = setup(c)
    async def active(*args):
        return {"protocol": "isolated-draft-debug-v1", "active": {
            "source_agent": "foreign", "source_version": "1", "private": "not-for-this-target"}}
    monkeypatch.setattr(bridge.debug, 'active', active)
    response = c.get(f'/builder/sessions/{sid}/debug/attempts', headers=h)
    assert response.status_code == 200
    assert response.json()['busy_other_target'] is True
    assert response.json()['active'] is None
    assert 'private' not in response.text
