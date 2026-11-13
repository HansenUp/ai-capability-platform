"""V6 raw choice schema and pinned eight-call budget preserve all history."""
import hashlib

import pytest
from jsonschema import Draft202012Validator

from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_loop as contract
from runtime.execution import builder_managed_profiles as profiles
from runtime.state import db


@pytest.mark.parametrize('version,digest', [
    ('managed-builder-v1', '049c98106525efe9846c428de65b52d02866dcf1adf27ec6cc8a3230d9e75977'),
    ('managed-builder-v2', '69dca70d3fc84b317f3f2661a73038b4b93e225f5e8c31218c37c9b75a43faf1'),
    ('managed-builder-v3', '5cd215430bba3cbe08b7a606806e01fcaa5fb66182910bb8774f15a15fee7f1e'),
    ('managed-builder-v4', '9b1228cca7bfbc337694c64c011bba456aace25b78edbaa08ad8f97cf8cfb0d2'),
    ('managed-builder-v5', '14f81cd2b2c8b60ee04e84cba6224a1bcd0db819121a62db97be5745abe58bf8'),
])
def test_historical_definitions_keep_exact_digest_and_legacy_budget(monkeypatch, version, digest):
    monkeypatch.setenv('BUILDER_MANAGED_MAX_WALL_SECONDS', '1800')
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v14')
    fields = definition.canonical_fields('default', version)
    assert definition.definition_digest('default', version) == digest
    assert definition.matches(db.AgentVersion(**fields))
    marker = fields['config']['managed_builder']
    assert 'max_native_calls' not in marker and 'execution_choice_version' not in marker
    assert 'execution_choice_contract_digest' not in marker
    assert profiles.native_call_limit(version) == 6
    assert definition.tool_definitions(version) == contract.tool_definitions()
    with pytest.raises(ValueError):
        profiles.for_execution(version)


def test_actual_v6_pins_raw_schema_choice_contract_and_budget(monkeypatch):
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v14')
    selected = profiles.current()
    decision = selected.decision
    fields = definition.canonical_fields('default')
    marker = fields['config']['managed_builder']
    assert fields['version'] == selected.version == 'managed-builder-v6'
    assert marker['max_native_calls'] == profiles.native_call_limit(selected.version) == 8
    assert marker['execution_choice_version'] == decision.CHOICE_CONTRACT_VERSION
    assert marker['execution_choice_contract_digest'] == decision.choice_contract_digest()
    assert marker['tool_catalog_version'] == 'builder-managed-tool-catalog-v2'
    assert marker['tool_catalog_digest'] == decision.tool_catalog_digest()
    assert marker['tool_schema_digest'] == hashlib.sha256(definition.canonical(decision.raw_tool_definitions())).hexdigest()
    assert marker['tool_schema_digest'] != hashlib.sha256(definition.canonical(contract.tool_definitions())).hexdigest()
    assert definition.matches(db.AgentVersion(**fields))
    actual = definition.assemble(db.AgentVersion(**fields))
    assert [t.input_schema for t in actual.tools] == [t.input_schema for t in definition.tool_specs(selected.version)]
    assert definition.tool_specs() == definition.tool_specs(definition.VERSION)


def test_raw_selection_reaches_versioned_spec_and_checker_without_lowering(monkeypatch):
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v14')
    raw = {'name': 'propose_intent', 'arguments': {'intent': {
        'decision': 'propose', 'persona': {'kind': 'set', 'value': 'Public helper'},
        'execution': {'selection': 'chat.default'}, 'harness': {'kind': 'keep'},
        'config': {'kind': 'keep'}, 'question': None}}}
    new = next(t for t in definition.tool_specs('managed-builder-v6') if t.name == 'propose_intent')
    old = next(t for t in definition.tool_specs() if t.name == 'propose_intent')
    Draft202012Validator(new.input_schema).validate(raw['arguments'])
    assert list(Draft202012Validator(old.input_schema).iter_errors(raw['arguments']))
    checked = profiles.current().decision.check_call(raw)
    assert checked['arguments']['intent']['execution'] == {'selection': 'chat.default'}
    with pytest.raises(ValueError):
        contract.check_call(raw)


@pytest.mark.parametrize('field', ['max_native_calls', 'execution_choice_version', 'execution_choice_contract_digest'])
def test_v6_definition_tampering_fails_matching(monkeypatch, field):
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v14')
    fields = definition.canonical_fields('default')
    fields['config']['managed_builder'][field] = 6 if field == 'max_native_calls' else 'tampered'
    assert not definition.matches(db.AgentVersion(**fields))
