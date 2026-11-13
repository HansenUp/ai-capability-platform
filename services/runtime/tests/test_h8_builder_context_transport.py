"""Pure HTTP codec boundaries using real expanded Runtime PlanInput, no inference."""
import base64
import json

import pytest

from ai_contract import builder_context_transport as transport
from runtime.execution.builder_planner import PlanInput


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv('BUILDER_CONTEXT_PROOF_SECRET', '01'*32)
    monkeypatch.setattr(transport.time, 'time', lambda: 1000)


def expanded():
    return PlanInput.model_validate({'message':'需要天气助手'}).model_dump(mode='json')


def header(body=None, sid='a'*32):
    return transport.make_context_header(expanded() if body is None else body,
                                         tenant='tenant', subject='human:alice', session_id=sid)


def check(value, body=None, **scope):
    return transport.verify_context_header(value, expanded() if body is None else body,
                                           **({'tenant':'tenant', 'subject':'human:alice'} | scope))


def encoded(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip('=')


def test_console_full_json_and_runtime_default_expansion_agree(configured):
    # Console builds these four keys explicitly; Runtime expands optional defaults.
    console_input = {'message':'需要天气助手', 'history':[], 'baseline':None, 'capabilities':None}
    runtime_input = PlanInput.model_validate(json.loads(json.dumps(console_input))).model_dump(mode='json')
    value = header(console_input)
    assert '=' not in value
    assert check(value, runtime_input)['session_id'] == 'a'*32


def test_exact_input_scope_and_session_proof_cannot_be_rebound(configured):
    value = header()
    for body,scope in [(expanded() | {'message':'different'}, {}),
                       (expanded(), {'tenant':'other'}), (expanded(), {'subject':'human:bob'})]:
        with pytest.raises(ValueError, match='^Builder observation proof is invalid$'):
            check(value, body, **scope)
    proof = json.loads(base64.urlsafe_b64decode(value + '='*(-len(value)%4)))
    proof['session_id'] = 'b'*64
    with pytest.raises(ValueError):
        check(encoded(json.dumps(proof).encode()))


@pytest.mark.parametrize('value', [None, '', 'a', '%%%bad', 'YWJj=', 'a'*4097, '_w', 'e30'])
def test_invalid_base64_utf8_oversized_and_empty_object(configured, value):
    with pytest.raises(ValueError, match='^Builder observation proof is invalid$'):
        check(value)


def test_duplicate_json_key_rejected_even_with_otherwise_valid_signature(configured):
    value = header()
    raw = base64.urlsafe_b64decode(value + '='*(-len(value)%4))
    duplicate = b'{"tenant":"tenant",' + raw[1:]
    with pytest.raises(ValueError, match='^Builder observation proof is invalid$'):
        check(encoded(duplicate))


@pytest.mark.parametrize('secret', [None, '', 'a'*63, 'a'*65, 'zz'*32, 'AB'*32, ' '*64])
def test_bad_or_missing_server_secret_fails_closed_without_sensitive_output(monkeypatch, secret):
    if secret is None:
        monkeypatch.delenv('BUILDER_CONTEXT_PROOF_SECRET', raising=False)
    else:
        monkeypatch.setenv('BUILDER_CONTEXT_PROOF_SECRET', secret)
    for invoke in [lambda: header(), lambda: check('forged')]:
        with pytest.raises(transport.ContextProofUnavailable) as error:
            invoke()
        assert str(error.value) == 'Builder observation proof service is not configured'
        assert 'forged' not in str(error.value)
        if secret:
            assert secret not in str(error.value)


def test_signature_and_key_not_in_validation_errors(configured):
    value = header()
    with pytest.raises(ValueError) as error:
        check(value, expanded() | {'message':'changed'})
    assert str(error.value) == 'Builder observation proof is invalid'
    assert value not in str(error.value)
    assert '01'*32 not in str(error.value)
