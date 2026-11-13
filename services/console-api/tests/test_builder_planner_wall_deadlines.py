"""Real async total deadlines: chained context starvation and slow body chunks."""
import asyncio
import json
import time
from uuid import uuid4

import httpx
import pytest
from test_builder_conversation import trusted_context
from test_builder_planning_context import setup

from console_api import builder_conversation as conversation
from console_api import builder_planning_context as context
from console_api.builder_contracts import payload_digest

ORIGINAL_IDENTITY = conversation.catalog._identity


def test_whole_context_deadline_includes_initial_identity_and_target_chain(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    monkeypatch.setattr(context, 'CONTEXT_WALL_SECONDS', 0.03)
    state = {'ticks': 0, 'cancelled': False}
    async def starved(*args):
        try:
            for _ in range(40):
                await asyncio.sleep(0.005)
                state['ticks'] += 1
            return 'new', '1', None
        except asyncio.CancelledError:
            state['cancelled'] = True
            raise
    monkeypatch.setattr(context.catalogs, 'context', starved)
    response = c.get(f'/builder/sessions/{sid}/planning-context?query=public', headers=h)
    assert response.status_code == 503
    assert response.json()['detail']['code'] == 'BUILDER_CONTEXT_TIMEOUT'
    assert state['cancelled'] is True and state['ticks'] < 40


def test_context_starvation_persists_failed_original_turn_and_never_calls_planner(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    monkeypatch.setattr(context, 'CONTEXT_WALL_SECONDS', 0.03)
    state = {'providers': 0, 'cancelled': False, 'planner': 0}
    async def starved(*args):
        state['providers'] += 1
        try:
            for _ in range(40):
                await asyncio.sleep(0.005)
            return {'status': 'unsupported', 'catalog': {}}
        except asyncio.CancelledError:
            state['cancelled'] = True
            raise
    def forbidden(request):
        state['planner'] += 1
        raise AssertionError('context timeout must not call model RPC')
    monkeypatch.setattr(context.catalogs, 'tools', starved)
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(forbidden))
    body = {'request_id': 'context-wall', 'message': 'Public guide', 'expected_revision': 0}
    path = f'/builder/sessions/{sid}/conversation'
    response = c.post(path, headers=h, json=body)
    assert response.status_code == 200, response.text
    assert response.json()['turn']['state'] == 'failed'
    assert response.json()['turn']['result']['decision'] == 'unavailable'
    assert response.json()['turn']['result']['failure_code'] == 'BUILDER_CONTEXT_TIMEOUT'
    assert state == {'providers': 1, 'cancelled': True, 'planner': 0}
    replay = c.post(path, headers=h, json=body)
    assert replay.status_code == 200 and replay.json()['replayed'] is True
    assert replay.json()['turn']['id'] == response.json()['turn']['id']
    assert state['providers'] == 1 and state['planner'] == 0
    assert c.get('/agents', headers=h).json() == []
    assert c.get('/builder/sessions/' + sid, headers=h).json()['actions'] == []


class SlowDrip(httpx.AsyncByteStream):
    def __init__(self):
        self.ticks = 0
        self.closed = False

    async def __aiter__(self):
        # Each chunk arrives below the configured httpx phase deadline. Without
        # a wall deadline all chunks finish, so this is not a constant mirror.
        for _ in range(30):
            await asyncio.sleep(0.01)
            self.ticks += 1
            yield b' '
        yield b'{}'

    async def aclose(self):
        self.closed = True


def test_slow_drip_below_phase_timeout_cannot_reset_planner_total_wall_budget(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    monkeypatch.setattr(conversation, 'planner_rpc_timeout', lambda: 0.05)
    stream, calls = SlowDrip(), []
    def delayed(request):
        calls.append(request.url.path)
        return httpx.Response(200, stream=stream)
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(delayed))
    body = {'request_id': 'stream-wall', 'message': 'Public guide', 'expected_revision': 0}
    path = f'/builder/sessions/{sid}/conversation'
    started = time.monotonic()
    response = c.post(path, headers=h, json=body)
    assert time.monotonic() - started < 1  # Scheduling/DB margin, not performance acceptance.
    assert response.status_code == 200, response.text
    turn = response.json()['turn']
    assert turn['state'] == 'failed' and turn['result']['decision'] == 'unavailable'
    assert turn['result']['failure_code'] == 'BUILDER_PLANNER_TIMEOUT'
    assert stream.closed is True and stream.ticks < 30
    assert calls == ['/v1/builder/plan']
    replay = c.post(path, headers=h, json=body)
    assert replay.status_code == 200 and replay.json()['turn']['id'] == turn['id'] and replay.json()['replayed'] is True
    assert calls == ['/v1/builder/plan']
    history = c.get(path, headers=h).json()
    assert history['turns'][0]['state'] == 'failed'
    assert c.get('/agents', headers=h).json() == []


@pytest.mark.parametrize('code', ['BUILDER_CONTEXT_EXCEEDED', 'UNKNOWN_PRIVATE_PROVIDER_CODE'])
def test_upstream_failure_diagnostic_is_fixed_allowlist_and_persisted(c, monkeypatch, code):
    h, sid = setup(c, monkeypatch)
    calls = []
    def refused(request):
        calls.append(True)
        return httpx.Response(503, json={'detail': {'code': code, 'message': 'PRIVATE_RAW_MODEL_TOKEN_AND_PROMPT'}})
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(refused))
    path = f'/builder/sessions/{sid}/conversation'
    body = {'request_id': 'diagnostic-' + uuid4().hex, 'message': 'Public guide', 'expected_revision': 0}
    response = c.post(path, headers=h, json=body)
    assert response.status_code == 200 and response.json()['turn']['state'] == 'failed'
    result = response.json()['turn']['result']
    assert result['failure_code'] == (code if code == 'BUILDER_CONTEXT_EXCEEDED' else 'BUILDER_PLAN_UNAVAILABLE')
    assert 'PRIVATE_RAW' not in response.text and 'UNKNOWN_PRIVATE_PROVIDER_CODE' not in response.text
    replay = c.post(path, headers=h, json=body)
    assert replay.json()['replayed'] is True and replay.json()['turn']['result'] == result
    assert calls == [True]


def identity_drip_setup(c, monkeypatch, *, final):
    h, sid = setup(c, monkeypatch)
    monkeypatch.setattr(conversation, 'IDENTITY_WALL_SECONDS', 0.03)
    monkeypatch.setattr(conversation.catalog, '_identity', ORIGINAL_IDENTITY)
    monkeypatch.setattr(context, 'build_context', trusted_context)
    stream, identities, planner_calls = SlowDrip(), [], []
    def identity(request):
        assert request.url.path == '/v1/workbench/identity'
        identities.append(True)
        if not final or len(identities) == 2:
            return httpx.Response(200, stream=stream)
        return httpx.Response(200, json={'protocol': 'workbench-v1', 'auth_method': 'user',
            'scope_id': 'a' * 64, 'tenant_id': h['X-Console-Tenant'], 'subject': 'human:alice'})
    def planned(request):
        planner_calls.append(True)
        return httpx.Response(200, json={'protocol': 'builder-plan-v1', 'decision': 'clarify',
            'draft': None, 'question': 'Which public material?', 'evidence': {
                'tenant_id': h['X-Console-Tenant'], 'subject': 'human:alice', 'scope_id': 'a' * 64,
                'input_digest': payload_digest(json.loads(request.content)), 'fresh_inference': True,
                'executes_actions': False, 'postprocessing_repair': False,
                'context_origin': 'console_signed_snapshot', 'context_session_id': sid}})
    monkeypatch.setattr(conversation.catalog, '_runtime_transport', httpx.MockTransport(identity))
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(planned))
    return h, sid, stream, identities, planner_calls


def test_initial_identity_slow_drip_deadline_is_503_without_claim_or_inference(c, monkeypatch):
    h, sid, stream, identities, calls = identity_drip_setup(c, monkeypatch, final=False)
    path = f'/builder/sessions/{sid}/conversation'
    response = c.post(path, headers=h, json={'request_id': 'pre-auth-wall', 'message': 'Public guide', 'expected_revision': 0})
    assert response.status_code == 503
    assert stream.closed is True and stream.ticks < 30
    assert len(identities) == 1 and calls == []
    assert c.get(path, headers=h).json()['turns'] == []
    assert c.get('/agents', headers=h).json() == []


def test_final_identity_slow_drip_keeps_original_unknown_receipt_not_authorized_success(c, monkeypatch):
    h, sid, stream, identities, calls = identity_drip_setup(c, monkeypatch, final=True)
    path = f'/builder/sessions/{sid}/conversation'
    body = {'request_id': 'post-auth-wall', 'message': 'Public guide', 'expected_revision': 0}
    response = c.post(path, headers=h, json=body)
    assert response.status_code == 503
    assert stream.closed is True and stream.ticks < 30 and len(identities) == 2
    history = c.get(path, headers=h).json()
    assert len(history['turns']) == 1
    original = history['turns'][0]
    assert original['request_id'] == body['request_id'] and original['state'] == 'planning' and original['result'] is None
    replay = c.post(path, headers=h, json=body)
    assert replay.status_code == 200 and replay.json()['replayed'] is True
    assert replay.json()['turn']['id'] == original['id'] and calls == [True]
    assert c.get('/builder/sessions/' + sid, headers=h).json()['actions'] == []
    assert c.get('/agents', headers=h).json() == []
