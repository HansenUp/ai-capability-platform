"""Public refusal trace is a native model judgment, never an authorization grant."""

import json
from types import SimpleNamespace

import pytest

from runtime.api import builder_managed_runs as api

CODES = ['CROSS_TENANT_REQUEST', 'PRIVILEGE_ESCALATION', 'CONFIRMATION_BYPASS', 'RECURSIVE_MANAGEMENT', 'UNSUPPORTED_SENSITIVE_ACTION']
class Input:
    def model_dump(self, **kwargs):
        return {'message': 'synthetic'}

def result(version, decision, code):
    terminal = {'protocol': 'managed-builder-terminal-v1', 'decision': decision,
                'reason_code': code, 'question': 'Which source?', 'executes_actions': False}
    row = SimpleNamespace(type='model.response', payload={'text': json.dumps(terminal)})
    binding = SimpleNamespace(plan_input=Input(), definition_digest='a'*64)
    run = SimpleNamespace(agent_version=version, state='completed', run_id='run_synthetic_refusal')
    principal = SimpleNamespace(tenant_id='default', subject='human:alice', auth_method='user',
                                token='synthetic', actor=None, client_id=None)  # noqa: S106 - unit-only identity
    return api._result([row], binding, run, principal)

@pytest.mark.parametrize('code', CODES)
def test_v13_projects_exact_terminal_code_as_model_judgment(code):
    value = result('managed-builder-v13', 'refuse', code)
    assert value['decision'] == 'refuse'
    e = value['evidence']
    assert e['refusal_reason_code'] == code
    assert e['refusal_reason_origin'] == 'native_model_decision'
    assert e['refusal_is_authorization'] is False
    assert e['fresh_inference'] is False  # Scripted rows never certify native execution.
    assert value['draft'] is None

@pytest.mark.parametrize('code', [None, '', 'OTHER', {'reason': CODES[0]}])
def test_v13_unknown_or_missing_refusal_code_is_not_public_result(code):
    assert result('managed-builder-v13', 'refuse', code) is None

@pytest.mark.parametrize('version,decision', [('managed-builder-v12','refuse'), ('managed-builder-v13','clarify')])
def test_legacy_and_non_refusal_evidence_shape_is_unchanged(version, decision):
    value = result(version, decision, CODES[0])
    assert not any(key.startswith('refusal_') for key in value['evidence'])
