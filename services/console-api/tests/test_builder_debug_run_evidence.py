"""Real Console current-owner checks with read-only Runtime transport doubles."""
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from console_api import builder_debug as bridge


def setup(c, monkeypatch, *, mutation=None, source_status=200, final_revoked=False):
    tenant, attempt = uuid4().hex, str(uuid4())
    headers = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': tenant,
               'X-AI-User-Token': 'synthetic-current-human'}
    sid = c.post('/builder/sessions', headers=headers, json={'agent_id': 'bound-rag', 'version': '1'}).json()['session']['id']
    monkeypatch.setenv('CONSOLE_DRAFT_DEBUG', '1')
    monkeypatch.setenv('DRAFT_DEBUG_CONSOLE_SECRET', 's' * 64)
    async def identity(token, op):
        if token != 'synthetic-current-human' or op.user != 'alice' or op.tenant != tenant:  # noqa: S105 - synthetic fixture
            raise HTTPException(403, 'current signed user mismatch')
        return 'human:alice'
    monkeypatch.setattr(bridge.debug, '_identity', identity)
    # C-SEL-15：Runtime attempt 回执必带三字段＋只读恢复标注（Console 侧严格校验）。
    row = {'protocol': 'isolated-draft-debug-v1', 'attempt_id': attempt, 'debug_id': 'debug-owned',
           'source_agent': 'bound-rag', 'source_version': '1', 'snapshot_digest': 'a' * 64,
           'status': 'COMMITTED', 'execution_kind': 'draft_debug_run', 'dispatch_state': 'committed',
           'continuation_available': False, 'recovery_semantics': 'readonly_recovery',
           'result': {'execution_mode': 'local_real', 'run_id': 'run_owned', 'snapshot_digest': 'a' * 64}}
    reference = {'document_id': str(uuid4()), 'version': '1', 'sha256': 'b' * 64, 'top_k': 3}
    evidence = {'protocol': 'isolated-draft-run-evidence-v1',
                **{key: row[key] for key in ('attempt_id', 'debug_id', 'source_agent', 'source_version', 'snapshot_digest')},
                'run_id': 'run_owned', 'run_state': 'completed', 'rag_reference': reference,
                'items': [{'seq': 7, 'type': 'rag.retrieved', 'payload': {
                    **{key: reference[key] for key in ('document_id', 'version', 'sha256')},
                    'citations': [{'text': 'current authorized public synthetic source'}]}, 'ts': '2026-11-08T00:00:00+00:00'}],
                'complete': True, 'model_prompt': 'must-not-leak'}
    if mutation:
        mutation(row, evidence)
    calls, inspections = [], []
    def handler(request):
        if request.url.path.endswith('/acknowledge'):
            assert request.method == 'POST'
            calls.append(request.url.path)
            return httpx.Response(200, json={'acknowledged': True})
        assert request.method == 'GET'
        assert request.headers['authorization'] == 'Bearer synthetic-current-human'
        calls.append(request.url.path)
        if request.url.path.endswith('/run-evidence'):
            return httpx.Response(source_status, json=evidence)
        inspections.append(True)
        value = deepcopy(row)
        if final_revoked and len(inspections) > 1:
            value['result']['content_available'] = False
        return httpx.Response(200, json=value)
    monkeypatch.setattr(bridge.debug, '_transport', httpx.MockTransport(handler))
    return headers, sid, attempt, calls


def url(sid, attempt):
    return f'/builder/sessions/{sid}/debug/attempts/{attempt}/run-evidence'


def test_owned_historical_run_rag_evidence_only_no_new_run_or_state_write(c, monkeypatch):
    h, sid, aid, calls = setup(c, monkeypatch)
    before = c.get('/builder/sessions/' + sid, headers=h).json()
    response = c.get(url(sid, aid), headers=h)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value['session_id'] == sid and value['tenant_id'] == h['X-Console-Tenant'] and value['user_id'] == 'alice'
    assert value['source_agent'] == 'bound-rag' and value['source_version'] == '1'
    assert value['run_id'] == 'run_owned' and value['items'][0]['seq'] == 7
    assert value['items'][0]['payload']['citations'][0]['text'] == 'current authorized public synthetic source'
    assert 'must-not-leak' not in response.text and 'model_prompt' not in response.text
    assert response.headers['cache-control'] == 'no-store'
    assert c.get('/builder/sessions/' + sid, headers=h).json() == before
    assert c.get('/agents', headers=h).json() == []
    assert calls == [f'/v1/draft-debug/attempts/{aid}', f'/v1/draft-debug/attempts/{aid}/run-evidence',
                     f'/v1/draft-debug/attempts/{aid}']


@pytest.mark.parametrize('change', ['human', 'tenant', 'role', 'token'])
def test_current_owner_identity_rejected_before_any_content_lookup(c, monkeypatch, change):
    h, sid, aid, calls = setup(c, monkeypatch)
    names = {'human': ('X-Console-User', 'bob'), 'tenant': ('X-Console-Tenant', 'foreign'),
             'role': ('X-Console-Role', 'USER'), 'token': ('X-AI-User-Token', 'wrong')}
    key, value = names[change]
    h[key] = value
    assert c.get(url(sid, aid), headers=h).status_code in {403, 404}
    assert calls == []


@pytest.mark.parametrize('field', ['attempt_id', 'debug_id', 'source_agent', 'source_version', 'snapshot_digest', 'run_id'])
def test_foreign_or_changed_evidence_binding_is_never_returned(c, monkeypatch, field):
    def mutate(row, value):
        value[field] = 'foreign'
    h, sid, aid, _ = setup(c, monkeypatch, mutation=mutate)
    response = c.get(url(sid, aid), headers=h)
    assert response.status_code == 502 and 'citations' not in response.text


@pytest.mark.parametrize('bad', ['other_event', 'source_pin', 'oversize', 'count', 'sequence', 'no_reference', 'private_field'])
def test_invalid_secret_event_source_and_bounds_fail_closed(c, monkeypatch, bad):
    def mutate(row, value):
        if bad == 'other_event':
            value['items'][0]['type'] = 'model.request'
        elif bad == 'source_pin':
            value['items'][0]['payload']['sha256'] = '0' * 64
        elif bad == 'oversize':
            value['items'][0]['payload']['secret'] = 'x' * (128 * 1024)
        elif bad == 'count':
            value['items'] *= 11
        elif bad == 'sequence':
            value['items'][0]['seq'] = True
        elif bad == 'private_field':
            value['items'][0]['payload']['nested'] = [{'raw_prompt': 'must not leak'}]
        else:
            value['rag_reference'] = None
    h, sid, aid, _ = setup(c, monkeypatch, mutation=mutate)
    assert c.get(url(sid, aid), headers=h).status_code == 502


@pytest.mark.parametrize('status', [401, 403, 404, 409, 503])
def test_runtime_source_rejection_does_not_return_cached_evidence(c, monkeypatch, status):
    h, sid, aid, _ = setup(c, monkeypatch, source_status=status)
    response = c.get(url(sid, aid), headers=h)
    assert response.status_code == status and 'citations' not in response.text


def test_permission_lost_after_content_lookup_rejects_response(c, monkeypatch):
    h, sid, aid, _ = setup(c, monkeypatch, final_revoked=True)
    response = c.get(url(sid, aid), headers=h)
    assert response.status_code == 403 and 'citations' not in response.text


def test_source_denial_preserves_original_inspect_and_explicit_acknowledgement(c, monkeypatch):
    h, sid, aid, calls = setup(c, monkeypatch, final_revoked=True)
    assert c.get(url(sid, aid), headers=h).status_code == 403
    base = f'/builder/sessions/{sid}/debug/attempts/{aid}'
    inspected = c.get(base, headers=h)
    assert inspected.status_code == 200 and inspected.json()['result']['content_available'] is False
    acknowledged = c.post(base + '/acknowledge', headers=h, json={'fingerprint': 'c' * 64, 'revision': 1})
    assert acknowledged.status_code == 200 and acknowledged.json()['acknowledged'] is True
    assert calls[-1].endswith('/acknowledge')
    assert all(not path.endswith('/execute') for path in calls)


def test_client_cannot_select_another_run_or_source(c, monkeypatch):
    h, sid, aid, calls = setup(c, monkeypatch)
    assert c.get(url(sid, aid) + '?run_id=foreign', headers=h).status_code == 422
    assert calls == []


def test_nonterminal_partial_evidence_stays_explicitly_incomplete(c, monkeypatch):
    def mutate(row, value):
        value['complete'] = False
        value['run_state'] = 'running'
    h, sid, aid, _ = setup(c, monkeypatch, mutation=mutate)
    response = c.get(url(sid, aid), headers=h)
    assert response.status_code == 200
    assert response.json()['complete'] is False and response.json()['run_state'] == 'running'
