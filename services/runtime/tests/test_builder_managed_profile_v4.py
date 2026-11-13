"""Explicit V4 execution leaves all three historical definitions read-only."""
from functools import partial

import pytest

from runtime import model_versions
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_profiles as profiles
from runtime.state import db


@pytest.mark.parametrize('version,digest', [
    ('managed-builder-v1', '049c98106525efe9846c428de65b52d02866dcf1adf27ec6cc8a3230d9e75977'),
    ('managed-builder-v2', '69dca70d3fc84b317f3f2661a73038b4b93e225f5e8c31218c37c9b75a43faf1'),
    ('managed-builder-v3', '5cd215430bba3cbe08b7a606806e01fcaa5fb66182910bb8774f15a15fee7f1e'),
])
def test_old_canonical_digest_survives_v12_selector(client, monkeypatch, version, digest):
    monkeypatch.setenv('BUILDER_MANAGED_MAX_WALL_SECONDS', '1800')
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v12')
    old = db.AgentVersion(**definition.canonical_fields('default', version))
    assert definition.definition_digest('default', version) == digest
    assert 'tool_catalog_version' not in old.config['managed_builder']
    assert 'tool_catalog_digest' not in old.config['managed_builder']
    assert definition.matches(old)
    assert definition.assemble(old).system_prompt == old.system_prompt
    assert profiles.current().version == 'managed-builder-v4'
    with pytest.raises(ValueError):
        profiles.for_execution(version)
    from runtime.execution import builder_model14
    def no_asset_reverification():
        raise AssertionError('Historical execution must fail before model asset verification')
    monkeypatch.setattr(builder_model14, 'verify', no_asset_reverification)
    with pytest.raises(model_versions.ModelVersionError):
        client.portal.call(partial(model_versions.verify_execution, old))


def test_actual_v4_canonical_uses_only_current_module_and_existing_contract(monkeypatch):
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v12')
    selected = profiles.current()
    fields = definition.canonical_fields('default')
    assert fields['version'] == definition.current_version() == selected.version == 'managed-builder-v4'
    assert fields['system_prompt'] == selected.decision.SYSTEM
    assert fields['config']['managed_builder']['decision_policy'] == 'builder-managed-tool-decision-v12'
    assert fields['config']['managed_builder']['decision_projection_version'] == selected.decision.PROJECTION_VERSION
    assert fields['config']['managed_builder']['tool_catalog_version'] == selected.decision.TOOL_CATALOG_VERSION
    assert fields['config']['managed_builder']['tool_catalog_digest'] == selected.decision.tool_catalog_digest()
    assert definition.matches(db.AgentVersion(**fields))
    assert definition.assemble(db.AgentVersion(**fields)).system_prompt == selected.decision.SYSTEM
    assert definition.VERSION == 'managed-builder-v1'
    assert definition.SYSTEM == profiles.by_version('managed-builder-v1').decision.SYSTEM
    for version in ('managed-builder-v1', 'managed-builder-v2', 'managed-builder-v3'):
        assert selected.decision.CandidateRejected is not profiles.by_version(version).decision.CandidateRejected


@pytest.mark.parametrize('mutation', ['catalog_digest', 'catalog_version', 'guide_changed'])
def test_v4_guide_is_part_of_immutable_actual_definition(monkeypatch, mutation):
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v12')
    decision = profiles.current().decision
    fields = definition.canonical_fields('default')
    original_digest = definition.definition_digest('default')
    if mutation == 'catalog_digest':
        fields['config']['managed_builder']['tool_catalog_digest'] = 'f' * 64
    elif mutation == 'catalog_version':
        fields['config']['managed_builder']['tool_catalog_version'] = 'unregistered-guide'
    else:
        monkeypatch.setattr(decision, 'tool_catalog_digest', lambda: 'f' * 64)
        assert definition.definition_digest('default') != original_digest
    assert not definition.matches(db.AgentVersion(**fields))
