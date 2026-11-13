"""Managed admission/callback proofs bind role, Run, source and exact arguments."""
import copy

import pytest

from ai_contract import builder_managed_transport as wire


@pytest.fixture
def scope(monkeypatch):
    monkeypatch.setenv('BUILDER_CONTEXT_PROOF_SECRET', 'ab' * 32)
    return {'tenant': 'tenant-a', 'subject': 'human:alice', 'session_id': '1' * 32}


def test_admission_binds_the_entire_server_envelope_and_is_not_a_tool_packet(scope):
    binding = {'session_id': scope['session_id'], 'turn_id': '2' * 32, 'operator_role': 'ADMIN',
               'definition_digest': '3' * 64, 'protocol': 'managed-builder-input-v1',
               'plan_input': {'message': 'Build from this natural request', 'history': [], 'baseline': None,
                              'capabilities': None}}
    packet = wire.admission_payload('run_' + '4' * 20, binding)
    header = wire.sign_packet(packet, **scope)
    assert wire.verify_packet(header, packet, **scope)['session_id'] == scope['session_id']
    for field, value in [('operator_role', 'PLATFORM_ADMIN'), ('turn_id', '5' * 32),
                         ('definition_digest', '6' * 64)]:
        altered = copy.deepcopy(packet)
        altered['binding'][field] = value
        with pytest.raises(ValueError):
            wire.verify_packet(header, altered, **scope)
    with pytest.raises(ValueError):
        wire.verify_packet(header, wire.tool_payload({}, session_id=scope['session_id'],
                           turn_id='2' * 32, operator_role='ADMIN'), **scope)


@pytest.mark.parametrize('change', ['role', 'tool', 'candidate', 'run', 'session'])
def test_callback_cannot_be_replayed_with_different_role_run_arguments_or_candidate(scope, change):
    body = {'run_id': 'run_' + '4' * 20, 'call_id': '5' * 32, 'candidate': None,
            'compilation_evidence': None, 'tool_call': {'name': 'read_current_draft', 'arguments': {}}}
    packet = wire.tool_payload(body, session_id=scope['session_id'], turn_id='2' * 32, operator_role='ADMIN')
    header = wire.sign_packet(packet, **scope)
    assert wire.verify_packet(header, packet, **scope)
    altered = copy.deepcopy(packet)
    if change == 'role':
        altered['operator_role'] = 'PLATFORM_ADMIN'
    elif change == 'tool':
        altered['body']['tool_call']['name'] = 'confirm_draft'
    elif change == 'candidate':
        altered['body']['candidate'] = {'config': {'tools': ['unobserved.secret']}}
    elif change == 'run':
        altered['body']['run_id'] = 'run_' + '6' * 20
    else:
        altered['session_id'] = '7' * 32
    with pytest.raises(ValueError):
        wire.verify_packet(header, altered, **scope)


def test_same_packet_cannot_be_read_for_another_human_tenant_or_session(scope):
    packet = wire.admission_payload('run_' + '4' * 20, {})
    header = wire.sign_packet(packet, **scope)
    for key, value in [('tenant', 'tenant-b'), ('subject', 'human:bob'), ('session_id', '8' * 32)]:
        with pytest.raises(ValueError):
            wire.verify_packet(header, packet, **{**scope, key: value})
