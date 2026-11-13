"""Builder confirmation really verifies changed Skill refs before any draft write."""
from uuid import uuid4

import httpx

from console_api import builder_skill_save as guard


def test_skill_dependency_denial_keeps_proposal_and_draft_then_explicit_confirm_saves_once(c, monkeypatch):
    tenant = uuid4().hex
    headers = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": tenant,
               "X-AI-User-Token": "synthetic"}
    config = {"tools": ["ticket.search", "ticket.get"], "x_keep": {"typed": [False, None, 3]}}
    initial = c.post('/agents', headers=headers, json={"agent_id": "skill-target", "version": "1",
                    "expected_revision": 0, "system_prompt": "Keep persona", "config": config}).json()
    session = c.post('/builder/sessions', headers=headers,
                     json={"agent_id": "skill-target", "version": "1"}).json()['session']
    draft = {key: initial[key] for key in ('system_prompt', 'model_alias', 'harness', 'config')}
    draft['config'] = {**config, "skills": [{"name": "ticket-summary", "version": "1.0.0"}]}
    proposal = c.post(f"/builder/sessions/{session['id']}/proposals", headers=headers,
                      json={"request_id": str(uuid4()), "expected_revision": 1,
                            "message": "Add the selected Skill", "draft": draft})
    assert proposal.status_code == 201, proposal.text
    action = proposal.json()['action']
    denied = True
    calls = []

    async def identity(token, op):
        assert token == 'synthetic' and op.tenant == tenant and op.user == 'alice'  # noqa: S105 -- test credential
        return 'human:alice'

    async def source(method, path, **kwargs):
        calls.append((method, path, kwargs.get('json')))
        if path.startswith('/skills/') and method == 'GET':
            return httpx.Response(200, json={"name": "ticket-summary", "version": "1.0.0", "tenant": tenant,
                "status": "listed", "manifest_sha256": 'a' * 64, "manifest": {
                    "name": "ticket-summary", "version": "1.0.0", "tenant": tenant,
                    "capabilities": ['cap.ticket.search', 'cap.ticket.get'], "risk_level": "read"}})
        if path == '/authz/check':
            assert kwargs['json']['agent'] == 'skill-target'
            assert kwargs['json']['agent_version'] == '1'
            return httpx.Response(200, json={"decision": "deny" if denied else "allow"})
        assert path == '/skills/resolve'
        assert kwargs['json']['tools'] == config['tools']
        return httpx.Response(200, json={"lock": [{"name": "ticket-summary", "version": "1.0.0",
                                                  "manifest_sha256": 'a' * 64}], "risk_level": "read"})

    monkeypatch.setattr(guard.capability_catalog, '_identity', identity)
    monkeypatch.setattr(guard.gateway_client, 'request', source)
    path = f"/builder/sessions/{session['id']}/actions/{action['id']}/confirm"
    body = {"payload_digest": action['payload_digest']}
    rejected = c.post(path, headers=headers, json=body)
    assert rejected.status_code == 409, rejected.text
    detail = c.get(f"/builder/sessions/{session['id']}", headers=headers).json()
    assert detail['session']['pending_action_id'] == action['id']
    assert detail['session']['revision'] == proposal.json()['session']['revision']
    assert detail['actions'][0]['state'] == 'pending'
    assert detail['baseline'] == {key: initial[key] for key in detail['baseline']}
    assert c.get('/agents', headers=headers).json() == [initial]
    assert not any(p == '/skills/resolve' for _, p, _ in calls)
    denied = False
    accepted = c.post(path, headers=headers, json=body)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()['action']['result']['config'] == draft['config']
    assert accepted.json()['action']['result']['revision'] == 2
    calls_before_replay = len(calls)
    replay = c.post(path, headers=headers, json=body)
    assert replay.status_code == 200 and replay.json()['replayed'] is True
    assert len(calls) == calls_before_replay
