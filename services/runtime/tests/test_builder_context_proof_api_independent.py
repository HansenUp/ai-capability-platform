"""Real Runtime app/HTTP proof boundary; mocked completion is never LLM evidence."""
import base64
import hashlib
import json
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from runtime.api import builder_planner as api
from runtime.api.auth import Principal, current_principal
from runtime.execution import builder_planner as planner

SECRET = '74' * 32
SUBJECT = 'human:proof-reader'
TENANT = 'independent-proof-tenant'
SESSION = '6' * 64


def context():
    value = {'protocol': 'builder-planning-context-v1', 'query': '公开索引',
             'tools': {'status': 'verified_matches', 'items': [{'id': 'observed-tool', 'name': 'public.lookup'}]},
             'skills': {'status': 'no_verified_matches', 'items': []},
             'resources': {'status': 'no_verified_matches', 'items': []},
             'models': {'status': 'unsupported', 'items': []},
             'complete': False, 'selection_is_authorization': False}
    return value | {'context_digest': hashlib.sha256(planner.canonical(value).encode()).hexdigest()}


def body():
    return {'message': '为公开资料配置检索草稿，只提案。', 'capabilities': context()}


def expanded(value):
    return planner.PlanInput.model_validate(value).model_dump(mode='json')


@pytest.fixture
def endpoint(monkeypatch):
    from runtime.api.audit import AuditMiddleware
    from runtime.main import app
    monkeypatch.setenv('RUNTIME_BUILDER_PLANNER', '1')
    monkeypatch.setenv('BUILDER_CONTEXT_PROOF_SECRET', SECRET)
    monkeypatch.setattr(api.auth, 'settings', replace(api.auth.settings, runtime_env='dev', auth_required=True))
    calls = []
    async def complete(value):
        calls.append(value.model_dump(mode='json'))
        return {'plan': {'decision': 'clarify', 'draft': None, 'question': '需要哪种资料？'},
                'evidence': {'executes_actions': False, 'context_is_authorization': False}}
    async def isolated_audit(*args, **kwargs):
        pass
    monkeypatch.setattr(planner, 'complete', complete)
    monkeypatch.setattr(AuditMiddleware, '_record', isolated_audit)
    prior = dict(app.dependency_overrides)
    app.dependency_overrides[current_principal] = lambda: Principal(
        subject=SUBJECT, tenant_id=TENANT, auth_method='user', token='synthetic-current-human')  # noqa: S106 - synthetic test identity
    # Without context-manager entry: no app lifespan, worker or real model starts.
    client = TestClient(app)
    try:
        yield client, calls, app
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prior)


def signed(value, **changes):
    from ai_contract.builder_context_proof import sign_context_proof
    return sign_context_proof(expanded(value), tenant=changes.get('tenant', TENANT),
                              subject=changes.get('subject', SUBJECT), session_id=SESSION,
                              secret=bytes.fromhex(changes.get('secret', SECRET)),
                              now=changes.get('now', int(time.time())))


def encoded(proof):
    raw = json.dumps(proof, ensure_ascii=False, separators=(',', ':')).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip('=')


def post(client, value, proof=None):
    return client.post('/v1/builder/plan', json=value,
                       headers={} if proof is None else {'X-Builder-Context-Proof': proof})


def test_signed_console_context_binds_current_human_and_expanded_defaults(endpoint):
    client, calls, _ = endpoint
    value = body()
    response = post(client, value, encoded(signed(value)))
    assert response.status_code == 200, response.text
    evidence = response.json()['evidence']
    assert evidence['context_origin'] == 'console_signed_snapshot'
    assert evidence['context_session_id'] == SESSION
    assert evidence['subject'] == SUBJECT and evidence['tenant_id'] == TENANT
    assert evidence['context_is_authorization'] is False and evidence['executes_actions'] is False
    assert calls == [expanded(value)]
    assert calls[0]['history'] == [] and calls[0]['baseline'] is None
    assert response.headers['cache-control'] == 'no-store'


@pytest.mark.parametrize('change', ['subject', 'tenant', 'wrong_key', 'expired', 'future', 'digest', 'signature', 'scope_claim'])
def test_invalid_proof_never_invokes_completion(endpoint, change):
    client, calls, _ = endpoint
    value = body()
    options = {'subject': {'subject': 'human:other'}, 'tenant': {'tenant': 'other-tenant'},
               'wrong_key': {'secret': '65' * 32}, 'expired': {'now': int(time.time()) - 200},
               'future': {'now': int(time.time()) + 200}}
    proof = signed(value, **options.get(change, {}))
    if change == 'digest':
        value['message'] += ' 修改意图'
    elif change == 'signature':
        proof['signature'] = '0' * 64
    elif change == 'scope_claim':
        proof['session_id'] = '7' * 64
    response = post(client, value, encoded(proof))
    assert response.status_code == 403, response.text
    assert calls == []
    assert response.headers['cache-control'] == 'no-store'


@pytest.mark.parametrize('header', [None, 'not-base64!', 'e30', '', 'A' * 20000])
def test_missing_malformed_or_oversized_header_does_not_infer(endpoint, header):
    client, calls, _ = endpoint
    assert post(client, body(), header).status_code == 403
    assert calls == []


@pytest.mark.parametrize('key', [None, '', 'nothex', 'a' * 62, 'a' * 66])
def test_missing_or_invalid_server_key_fails_closed_without_completion(endpoint, monkeypatch, key):
    client, calls, _ = endpoint
    proof = encoded(signed(body()))
    if key is None:
        monkeypatch.delenv('BUILDER_CONTEXT_PROOF_SECRET')
    else:
        monkeypatch.setenv('BUILDER_CONTEXT_PROOF_SECRET', key)
    assert post(client, body(), proof).status_code == 503
    assert calls == []


def test_raw_sparse_body_digest_is_not_expanded_input_digest(endpoint):
    from ai_contract.builder_context_proof import sign_context_proof
    client, calls, _ = endpoint
    value = body()
    sparse = sign_context_proof(value, tenant=TENANT, subject=SUBJECT, session_id=SESSION,
                               secret=bytes.fromhex(SECRET), now=int(time.time()))
    assert post(client, value, encoded(sparse)).status_code == 403
    assert calls == []


def test_modified_valid_catalog_requires_new_server_proof(endpoint):
    client, calls, _ = endpoint
    value = body()
    proof = encoded(signed(value))
    value['capabilities']['tools']['items'][0]['name'] = 'other.lookup'
    unsigned = {k: v for k, v in value['capabilities'].items() if k != 'context_digest'}
    value['capabilities']['context_digest'] = hashlib.sha256(planner.canonical(unsigned).encode()).hexdigest()
    assert post(client, value, proof).status_code == 403
    assert calls == []


def test_service_or_foreign_actor_cannot_use_valid_console_proof(endpoint):
    client, calls, app = endpoint
    for subject, actor, auth_method in [('service:builder', None, 'client_credentials'),
                                        (SUBJECT, 'agent:other', 'user')]:
        app.dependency_overrides[current_principal] = lambda subject=subject, actor=actor, auth_method=auth_method: Principal(
            subject=subject, tenant_id=TENANT, actor=actor, auth_method=auth_method,
            token='synthetic-current-human')  # noqa: S106 - synthetic test identity
        assert post(client, body(), encoded(signed(body()))).status_code == 403
    assert calls == []


def test_null_capabilities_never_claims_console_observation(endpoint, monkeypatch):
    client, calls, _ = endpoint
    monkeypatch.delenv('BUILDER_CONTEXT_PROOF_SECRET')
    response = post(client, {'message': '仅澄清用途'})
    assert response.status_code == 200, response.text
    assert response.json()['evidence'].get('context_origin') != 'console_signed_snapshot'
    assert response.json()['evidence'].get('context_session_id') is None
    assert len(calls) == 1


def test_duplicate_proof_claim_is_rejected_before_inference(endpoint):
    client, calls, _ = endpoint
    value = body()
    proof = signed(value)
    raw = json.dumps(proof, separators=(',', ':'))
    raw = '{"tenant":' + json.dumps(TENANT) + ',' + raw[1:]
    header = base64.urlsafe_b64encode(raw.encode()).decode().rstrip('=')
    assert post(client, value, header).status_code == 403
    assert calls == []


def test_explicit_defaults_and_json_key_order_share_exact_canonical_input(endpoint):
    client, calls, _ = endpoint
    value = body()
    proof = encoded(signed(value))
    wire = {'baseline': None, 'history': [], 'capabilities': value['capabilities'], 'message': value['message']}
    response = post(client, wire, proof)
    assert response.status_code == 200, response.text
    assert response.json()['evidence']['context_session_id'] == SESSION
    assert calls == [expanded(value)]
