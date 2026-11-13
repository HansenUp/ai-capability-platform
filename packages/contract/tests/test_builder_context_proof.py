"""Frozen negative cases for the pure service-origin proof contract."""
import copy

import pytest

from ai_contract.builder_context_proof import ContextProofError, sign_context_proof, verify_context_proof

KEY = bytes(range(32))
BODY = {'message': '创建天气助手', 'history': [], 'baseline': None,
        'capabilities': {'models': {'items': [], 'status': 'unavailable'}, 'complete': False}}
SCOPE = {'tenant': 'test-tenant', 'subject': 'human:alice', 'session_id': 'a'*32, 'secret': KEY, 'now': 1000}


def signed(**changes):
    return sign_context_proof(copy.deepcopy(BODY), **(SCOPE | changes))


def verify(proof, body=None, **changes):
    scope = {key: value for key, value in SCOPE.items() if key != 'session_id'}
    return verify_context_proof(proof, copy.deepcopy(BODY) if body is None else body, **(scope | changes))


def test_exact_input_replay_and_boundary_clocks_and_both_sid_lengths():
    for sid in ['a'*32, 'b'*64]:
        proof = signed(session_id=sid)
        for clock in [985, 1000, 1090]:
            assert verify(proof, now=clock, expected_session_id=sid)['session_id'] == sid
        assert verify(proof) == verify(proof)


def test_canonical_key_order_and_boolean_number_distinction():
    body = dict(reversed(list(BODY.items())))
    assert verify(signed(), body)['subject'] == 'human:alice'
    changed = copy.deepcopy(BODY)
    changed['capabilities']['complete'] = 0
    with pytest.raises(ContextProofError):
        verify(signed(), changed)


@pytest.mark.parametrize('proof', [None, {}, [], '', {'signature':'a'*64}])
def test_missing_or_wrong_proof_shape(proof):
    with pytest.raises(ContextProofError, match='^Builder context proof invalid$'):
        verify(proof)


@pytest.mark.parametrize('field,value', [
    ('version','other'), ('tenant','other'), ('subject','human:bob'), ('session_id','b'*32),
    ('session_id','a'*33), ('session_id','A'*32), ('session_id',None),
    ('input_digest','0'*64), ('input_digest','g'*64), ('signature','0'*64), ('signature',None),
    ('issued_at',True), ('issued_at',1000.0), ('issued_at',-1), ('issued_at','1000'),
])
def test_tampered_fields_rejected_with_generic_error(field, value):
    proof = signed()
    proof[field] = value
    with pytest.raises(ContextProofError, match='^Builder context proof invalid$'):
        verify(proof)


@pytest.mark.parametrize('change', [
    {'tenant':'other'}, {'subject':'human:bob'}, {'secret':b'x'*32},
    {'expected_session_id':'b'*32}, {'expected_session_id':'bad'}, {'now':1091}, {'now':984},
])
def test_scope_key_clock_binding(change):
    with pytest.raises(ContextProofError):
        verify(signed(), **change)


def test_extra_and_missing_claims_rejected():
    for proof in [signed() | {'extra':True}, {k:v for k,v in signed().items() if k != 'tenant'}]:
        with pytest.raises(ContextProofError):
            verify(proof)


@pytest.mark.parametrize('value', [float('nan'), float('inf'), float('-inf'), (1,2), {1:'bad'}, b'bad'])
def test_non_json_input_rejected_on_sign_and_verify(value):
    body = BODY | {'extra':value}
    with pytest.raises(ContextProofError):
        sign_context_proof(body, **SCOPE)
    with pytest.raises(ContextProofError):
        verify(signed(), body)


@pytest.mark.parametrize('change', [
    {'secret':b'x'*31}, {'secret':'x'*32}, {'secret':bytearray(32)}, {'now':True}, {'now':-1},
    {'tenant':''}, {'tenant':' '+ 'a'}, {'subject':'service:console'}, {'subject':'human:'},
    {'session_id':'bad'},
])
def test_signing_configuration_must_be_explicit_and_strict(change):
    with pytest.raises(ContextProofError):
        signed(**change)


def test_does_not_mutate_or_store_inputs_or_credentials():
    before = copy.deepcopy(BODY)
    proof = signed()
    claims = verify(proof)
    assert BODY == before
    assert set(proof) == {'version','input_digest','tenant','subject','session_id','issued_at','signature'}
    assert set(claims) == set(proof) - {'signature'}
    assert 'message' not in repr(proof) and 'secret' not in repr(proof)
