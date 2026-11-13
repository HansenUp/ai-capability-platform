"""Strict failed-plan metadata parsing and actual persisted Console receipts."""
import json
from copy import deepcopy

import httpx
import pytest
from test_builder_conversation import trusted_context
from test_builder_planning_context import setup

from console_api import builder_conversation as conversation
from console_api.builder_contracts import payload_digest
from console_api.builder_rejection_evidence import parse_rejection_evidence

CODE = 'BUILDER_PATCH_CONFLICT'


def failure(digest='a' * 64, tenant='one', subject='human:alice', sid='s'):
    return {'detail': {'code': CODE, 'message': 'No reliable local proposal produced; no action executed',
        'failure_evidence': {'protocol': 'builder-rejected-plan-response-v1', 'scope_id': 'b' * 64,
            'tenant_id': tenant, 'subject': subject, 'context_origin': 'console_signed_snapshot', 'context_session_id': sid,
            'rejected': {'protocol': 'builder-rejected-plan-evidence-v1', 'state': 'failed', 'decision': 'unavailable',
                'confirmable': False, 'executes_actions': False, 'code': CODE, 'failure_stage': 'patch_compile',
                'input_digest': digest, 'model_manifest_digest': None, 'prompt_sha256': 'c' * 64,
                'schema_sha256': 'd' * 64, 'raw_output_sha256': 'e' * 64, 'model_selection': 'qwen2.5-14b',
                'planning_policy': 'builder-typed-patch-v4', 'usage': {'input_tokens': 121, 'output_tokens': None}}}}}


def parse(value):
    return parse_rejection_evidence(httpx.Response(503, json=value), input_digest='a' * 64,
                                    tenant='one', subject='human:alice', session_id='s', code=CODE)


def test_exact_failed_scope_and_nullable_hash_usage_are_retained_without_permission_claims():
    value = failure()
    assert parse(value) == value['detail']['failure_evidence']
    assert parse(value)['rejected']['confirmable'] is False
    assert 'fresh_inference' not in parse(value)['rejected']


@pytest.mark.parametrize('policy', ['builder-typed-patch-v5', 'builder-declarative-intent-v6', 'builder-declarative-intent-v7'])
def test_reviewed_policy_evidence_retained_only_with_exact_bindings_and_no_extra(policy):
    value = failure()
    value['detail']['failure_evidence']['rejected']['planning_policy'] = policy
    assert parse(value) == value['detail']['failure_evidence']
    value['detail']['failure_evidence']['rejected']['input_digest'] = 'f' * 64
    assert parse(value) is None
    value['detail']['failure_evidence']['rejected']['input_digest'] = 'a' * 64
    value['detail']['failure_evidence']['rejected']['model_intent'] = {'decision': 'propose'}
    assert parse(value) is None


@pytest.mark.parametrize('code', ['BUILDER_INFERENCE_TIMEOUT', 'BUILDER_INFERENCE_CANCELLED'])
def test_explicit_inference_terminal_code_not_inferred_from_message(code):
    value = failure()
    value['detail']['code'] = code
    rejected = value['detail']['failure_evidence']['rejected']
    rejected.update(code=code, failure_stage='inference', planning_policy='builder-declarative-intent-v6')
    def read():
        return parse_rejection_evidence(httpx.Response(503, json=value), input_digest='a' * 64,
                                         tenant='one', subject='human:alice', session_id='s', code=code)
    assert read() == value['detail']['failure_evidence']
    rejected['failure_stage'] = 'unknown'
    assert read() is None
    rejected['failure_stage'] = 'inference'
    rejected['code'] = 'BUILDER_PLAN_UNAVAILABLE'
    assert read() is None
    rejected['code'] = code
    rejected['raw_output'] = 'must never persist'
    assert read() is None


@pytest.mark.parametrize('section', ['body', 'detail', 'outer', 'rejected', 'usage'])
@pytest.mark.parametrize('key', ['raw_output', 'action', 'proposal_action_id', 'unknown'])
def test_any_extra_field_discards_entire_diagnostic_not_just_projection(section, key):
    value = failure()
    outer = value['detail']['failure_evidence']
    locations = {'body': value, 'detail': value['detail'], 'outer': outer,
                 'rejected': outer['rejected'], 'usage': outer['rejected']['usage']}
    locations[section][key] = 'PRIVATE_DO_NOT_PERSIST'
    assert parse(value) is None


@pytest.mark.parametrize('field,value', [('scope_id', 'other'), ('tenant_id', 'other'), ('subject', 'human:bob'),
    ('context_session_id', 'other'), ('context_origin', 'caller_input_no_catalog'), ('protocol', 'other')])
def test_wrong_scope_metadata_is_not_retained(field, value):
    body = failure()
    body['detail']['failure_evidence'][field] = value
    assert parse(body) is None


@pytest.mark.parametrize('field,value', [('state', 'completed'), ('decision', 'propose'), ('confirmable', True),
    ('confirmable', 0), ('executes_actions', True), ('executes_actions', 0), ('code', 'BUILDER_PATCH_INVALID'),
    ('failure_stage', 'unknown-secret-stage'), ('input_digest', 'f' * 64), ('raw_output_sha256', 'bad'),
    ('planning_policy', 'builder-future-unreviewed'), ('model_selection', 'paid-provider')])
def test_wrong_binding_action_state_enum_or_hash_discards_diagnostic(field, value):
    body = failure()
    body['detail']['failure_evidence']['rejected'][field] = value
    assert parse(body) is None


@pytest.mark.parametrize('count', [True, False, -1, 1000001, 1.0, '1'])
def test_usage_is_nullable_strict_bounded_nonbool_integer(count):
    value = failure()
    value['detail']['failure_evidence']['rejected']['usage']['output_tokens'] = count
    assert parse(value) is None


def test_missing_field_duplicate_key_and_excessive_body_fail_closed():
    value = failure()
    del value['detail']['failure_evidence']['rejected']['model_manifest_digest']
    assert parse(value) is None
    raw = json.dumps(failure())
    raw = raw.replace('"scope_id":', '"scope_id":"' + 'b' * 64 + '","scope_id":', 1)
    kwargs = {'input_digest': 'a' * 64, 'tenant': 'one', 'subject': 'human:alice', 'session_id': 's', 'code': CODE}
    assert parse_rejection_evidence(httpx.Response(503, content=raw), **kwargs) is None
    assert parse_rejection_evidence(httpx.Response(503, content=' ' * 8193), **kwargs) is None
    assert parse_rejection_evidence(httpx.Response(200, json=failure()), **kwargs) is None


@pytest.mark.parametrize('corrupt', [False, True])
def test_current_input_bound_hashes_only_enter_persisted_failed_receipt_never_proposal(c, monkeypatch, corrupt):
    h, sid = setup(c, monkeypatch)
    monkeypatch.setattr(conversation.builder_planning_context, 'build_context', trusted_context)
    calls = []
    def refused(request):
        calls.append(True)
        value = failure(payload_digest(json.loads(request.content)), h['X-Console-Tenant'], 'human:alice', sid)
        if corrupt:
            value['detail']['failure_evidence']['rejected']['action'] = 'confirm'
        return httpx.Response(503, json=value)
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(refused))
    path = f'/builder/sessions/{sid}/conversation'
    body = {'request_id': 'failure-hashes', 'message': 'Public museum guide', 'expected_revision': 0}
    response = c.post(path, headers=h, json=body)
    assert response.status_code == 200, response.text
    turn = response.json()['turn']
    assert turn['state'] == 'failed' and turn['result']['decision'] == 'unavailable'
    if corrupt:
        assert 'rejection_evidence' not in turn['result']
    else:
        evidence = turn['result']['rejection_evidence']
        assert evidence['context_session_id'] == sid
        assert evidence['rejected']['input_digest'] == payload_digest(turn['input']['planner_input'])
        assert evidence['rejected']['raw_output_sha256'] == 'e' * 64
    assert 'proposal_action_id' not in turn['result'] and 'fresh_inference' not in turn['result']
    assert c.get('/builder/sessions/' + sid, headers=h).json()['actions'] == []
    assert c.get('/agents', headers=h).json() == []
    replay = c.post(path, headers=h, json=deepcopy(body))
    assert replay.json()['replayed'] is True and replay.json()['turn']['result'] == turn['result']
    assert calls == [True]
