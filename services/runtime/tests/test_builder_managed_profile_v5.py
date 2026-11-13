"""V5 immutable identity and no execution upgrade for V1–V4 history."""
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
    ('managed-builder-v4', '9b1228cca7bfbc337694c64c011bba456aace25b78edbaa08ad8f97cf8cfb0d2'),
])
def test_history_keeps_deployed_digest_and_never_reexecutes(client, monkeypatch, version, digest):
    monkeypatch.setenv('BUILDER_MANAGED_MAX_WALL_SECONDS', '1800')
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v13')
    old = db.AgentVersion(**definition.canonical_fields('default', version))
    assert definition.definition_digest('default', version) == digest
    assert definition.matches(old) and definition.assemble(old).system_prompt == old.system_prompt
    with pytest.raises(ValueError):
        profiles.for_execution(version)
    from runtime.execution import builder_model14
    def forbidden_verify():
        raise AssertionError('Historical execution must stop before assets/native')
    monkeypatch.setattr(builder_model14, 'verify', forbidden_verify)
    with pytest.raises(model_versions.ModelVersionError):
        client.portal.call(partial(model_versions.verify_execution, old))


def test_v5_binds_actual_module_and_retains_existing_tool_contract(monkeypatch):
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v13')
    selected = profiles.current()
    assert definition.current_version() == selected.version == 'managed-builder-v5'
    fields = definition.canonical_fields('default')
    previous = definition.canonical_fields('default', 'managed-builder-v4')
    assert fields['system_prompt'] == selected.decision.SYSTEM
    assert fields['config']['budget'] == previous['config']['budget']
    assert fields['config']['tools'] == previous['config']['tools']
    marker = fields['config']['managed_builder']
    old_marker = previous['config']['managed_builder']
    assert marker['tool_schema_digest'] == old_marker['tool_schema_digest']
    assert marker['tool_catalog_version'] == old_marker['tool_catalog_version'] == 'builder-managed-tool-catalog-v1'
    assert marker['tool_catalog_digest'] == old_marker['tool_catalog_digest'] == selected.decision.tool_catalog_digest()
    assert marker['decision_policy'] == selected.policy == 'builder-managed-tool-decision-v13'
    assert definition.matches(db.AgentVersion(**fields))
    assert definition.assemble(db.AgentVersion(**fields)).system_prompt == selected.decision.SYSTEM
