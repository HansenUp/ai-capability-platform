"""V3 opt-in retains exact historical V1/V2 definitions and disallows redrive."""
import json
from functools import partial

import pytest

from runtime import model_versions
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_profiles as profiles
from runtime.state import db


@pytest.mark.parametrize('version,digest', [
    ('managed-builder-v1', '049c98106525efe9846c428de65b52d02866dcf1adf27ec6cc8a3230d9e75977'),
    ('managed-builder-v2', '69dca70d3fc84b317f3f2661a73038b4b93e225f5e8c31218c37c9b75a43faf1'),
])
def test_old_canonical_identity_is_independent_of_current_v11(version, digest, monkeypatch):
    monkeypatch.setenv('BUILDER_MANAGED_MAX_WALL_SECONDS', '1800')
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v11')
    old = db.AgentVersion(**definition.canonical_fields('default', version))
    assert definition.definition_digest('default', version) == digest
    assert definition.matches(old)
    assert definition.assemble(old).system_prompt == old.system_prompt
    assert profiles.current().version == 'managed-builder-v3'
    with pytest.raises(ValueError):
        profiles.for_execution(version)


@pytest.mark.parametrize('old_version', ['managed-builder-v1', 'managed-builder-v2'])
def test_current_v11_does_not_reverify_or_run_old_models(client, monkeypatch, old_version):
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v11')
    old = db.AgentVersion(**definition.canonical_fields('default', old_version))
    from runtime.execution import builder_model14
    def forbidden_verify():
        raise AssertionError('Historical execution must be rejected before model asset verification')
    monkeypatch.setattr(builder_model14, 'verify', forbidden_verify)
    with pytest.raises(model_versions.ModelVersionError):
        client.portal.call(partial(model_versions.verify_execution, old))


def test_v3_actual_definition_binding_and_separate_candidate_exception(monkeypatch):
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v11')
    selected = profiles.current()
    assert selected.version == definition.current_version() == 'managed-builder-v3'
    assert selected.policy == 'builder-managed-tool-decision-v11'
    field = definition.canonical_fields('default')
    row = db.AgentVersion(**field)
    assert definition.matches(row)
    assert field['system_prompt'] == selected.decision.SYSTEM
    assert field['config']['managed_builder']['decision_policy'] == selected.policy
    assert field['config']['managed_builder']['decision_projection_version'] == selected.decision.PROJECTION_VERSION
    assert definition.assemble(row).system_prompt == selected.decision.SYSTEM
    original = {'message': 'Public synthetic helper.', 'history': [], 'baseline': None, 'capabilities': None}
    messages = definition.initial_messages('default', 'a' * 64, 'b' * 32, 'ADMIN', original)
    binding = json.loads(messages[0]['content'])
    assert set(binding) == {'protocol', 'session_id', 'turn_id', 'operator_role', 'definition_digest', 'plan_input'}
    assert binding['plan_input'] == original
    assert binding['definition_digest'] == definition.definition_digest('default', 'managed-builder-v3')
    assert selected.decision.CandidateRejected is not profiles.by_version('managed-builder-v1').decision.CandidateRejected
    assert selected.decision.CandidateRejected is not profiles.by_version('managed-builder-v2').decision.CandidateRejected
    assert definition.VERSION == 'managed-builder-v1'
    assert definition.SYSTEM == profiles.by_version('managed-builder-v1').decision.SYSTEM
