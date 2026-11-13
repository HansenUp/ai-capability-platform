"""Bookmarks recover navigation, but never replace current Runtime authorization."""
from uuid import uuid4

import httpx

from console_api import builder_debug, builder_quality


def scenario(c):
    h = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': uuid4().hex,
         'X-AI-User-Token': 'synthetic-terminal-token'}
    sid = c.post('/builder/sessions', headers=h, json={'agent_id': 'target', 'version': '1'}).json()['session']['id']
    return h, sid


def test_acknowledged_debug_bookmark_is_resolved_again_not_a_cached_run(c, monkeypatch):
    h, sid = scenario(c)
    aid = str(uuid4())
    current = {'attempt_id': aid, 'source_agent': 'target', 'source_version': '1',
               'status': 'COMMITTED', 'acknowledged': True, 'result': {'run_id': 'run_public'}}
    calls = []

    async def prepare(*args):
        return current

    async def active(*args):
        return {'protocol': 'isolated-draft-debug-v1', 'active': None}

    async def inspect(*args):
        calls.append('fresh inspect')
        return current

    monkeypatch.setattr(builder_debug.debug, 'prepare', prepare)
    monkeypatch.setattr(builder_debug.debug, 'active', active)
    monkeypatch.setattr(builder_debug.debug, 'inspect', inspect)
    assert c.post(f'/builder/sessions/{sid}/debug/attempts', headers=h, json={
        'attempt_id': aid, 'text': 'public', 'expected_digest': 'a' * 64}).status_code == 200
    value = c.get(f'/builder/sessions/{sid}/debug/attempts', headers=h)
    assert value.status_code == 200
    assert value.json()['active'] is None
    assert value.json()['previous_attempt']['result']['run_id'] == 'run_public'
    assert calls == ['fresh inspect']
    current.update(source_agent='other-target', result={'private': 'FOREIGN_DATA'})
    rejected = c.get(f'/builder/sessions/{sid}/debug/attempts', headers=h)
    assert rejected.json()['previous_attempt'] is None
    assert 'FOREIGN_DATA' not in rejected.text


def test_quality_bookmark_does_not_reveal_saved_capture_after_source_revocation(c, monkeypatch):
    h, sid = scenario(c)
    request_id = str(uuid4())
    revoked = False
    receipt = {'capture_id': str(uuid4()), 'agent_id': 'target', 'source_run_id': 'run_public',
               'preview_digest': 'b' * 64, 'input': 'PREVIOUS_CAPTURE_TEXT'}

    async def identity(*args):
        return 'human:alice'

    def runtime(request):
        if request.url.path == '/v1/runs/run_public':
            return httpx.Response(403 if revoked else 200, json={
                'run_id': 'run_public', 'agent_id': 'target', 'agent_version': '1', 'subject': 'human:alice', 'last_seq': 3})
        return httpx.Response(200, json=receipt)

    monkeypatch.setattr(builder_quality, '_identity', identity)
    monkeypatch.setattr(builder_quality, '_transport', httpx.MockTransport(runtime))
    confirmed = c.post(f'/builder/sessions/{sid}/quality/captures', headers=h, json={
        'run_id': 'run_public', 'fields': ['input'], 'expected_last_seq': 3,
        'request_id': request_id, 'preview_digest': 'b' * 64, 'consent': True})
    assert confirmed.status_code == 200, confirmed.text
    state = c.get(f'/builder/sessions/{sid}/quality/state', headers=h)
    assert state.status_code == 200
    assert state.json()['references']['capture']['value']['capture_id'] == receipt['capture_id']
    revoked = True
    denied = c.get(f'/builder/sessions/{sid}/quality/state', headers=h)
    assert denied.status_code == 403
    assert 'PREVIOUS_CAPTURE_TEXT' not in denied.text


def test_same_target_other_subject_run_is_refused_before_preview_or_capture(c, monkeypatch):
    h, sid = scenario(c)
    methods = []

    async def identity(*args):
        return 'human:alice'

    def runtime(request):
        methods.append(request.method)
        return httpx.Response(200, json={'run_id': 'run_other', 'agent_id': 'target', 'agent_version': '1',
                                        'subject': 'human:bob', 'private': 'OTHER_SUBJECT_TEXT'})

    monkeypatch.setattr(builder_quality, '_identity', identity)
    monkeypatch.setattr(builder_quality, '_transport', httpx.MockTransport(runtime))
    response = c.post(f'/builder/sessions/{sid}/quality/captures/preview', headers=h,
                      json={'run_id': 'run_other', 'fields': ['input'], 'expected_last_seq': 3})
    assert response.status_code == 404
    assert methods == ['GET']
    assert 'OTHER_SUBJECT_TEXT' not in response.text
