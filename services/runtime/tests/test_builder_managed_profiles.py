"""Explicit creation profile vs immutable actual-version historical identity."""

import json
from functools import partial

import pytest

from runtime import model_versions
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_profiles as profiles
from runtime.state import db


@pytest.mark.parametrize(
    "policy,version",
    [
        ("builder-managed-tool-decision-v9", "managed-builder-v1"),
        ("builder-managed-tool-decision-v10", "managed-builder-v2"),
        ("builder-managed-tool-decision-v11", "managed-builder-v3"),
        ("builder-managed-tool-decision-v12", "managed-builder-v4"),
        ("builder-managed-tool-decision-v13", "managed-builder-v5"),
        ("builder-managed-tool-decision-v14", "managed-builder-v6"),
    ],
)
def test_current_creation_is_explicit(policy, version, monkeypatch):
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", policy)
    assert profiles.current().version == definition.current_version() == version
    fields = definition.canonical_fields("default")
    assert fields["version"] == version and fields["system_prompt"] == profiles.by_version(version).decision.SYSTEM
    assert fields["config"]["managed_builder"]["decision_policy"] == policy


@pytest.mark.parametrize("policy", ["", "builder-managed-tool-decision-v999", "builder-managed-tool-decision-v9 "])
def test_unknown_or_unset_creation_never_falls_back(policy, monkeypatch):
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", policy)
    with pytest.raises(ValueError):
        definition.canonical_fields("default")


def test_historical_v1_identity_survives_v10_selector(monkeypatch):
    monkeypatch.setenv("BUILDER_MANAGED_MAX_WALL_SECONDS", "1800")
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-tool-decision-v9")
    fields = definition.canonical_fields("default")
    old_digest = definition.definition_digest("default")
    # Actual deployed C01 V9 identity, not a model-answer expectation.
    assert old_digest == "049c98106525efe9846c428de65b52d02866dcf1adf27ec6cc8a3230d9e75977"
    old = db.AgentVersion(**fields)
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-tool-decision-v10")
    new = db.AgentVersion(**definition.canonical_fields("default"))
    assert old.agent_id == new.agent_id and old.version != new.version
    assert definition.matches(old) and definition.matches(new)
    assert definition.definition_digest("default", old.version) == old_digest
    assert definition.assemble(old).system_prompt == old.system_prompt
    assert definition.assemble(new).system_prompt == new.system_prompt
    assert old.system_prompt != new.system_prompt
    new.system_prompt = old.system_prompt
    assert not definition.matches(new)
    with pytest.raises(ValueError):
        profiles.for_execution(old.version)


def test_profile_classes_do_not_cross_catch_or_upgrade():
    v9, v10 = profiles.by_version("managed-builder-v1").decision, profiles.by_version("managed-builder-v2").decision
    assert v9.CandidateRejected is not v10.CandidateRejected
    assert not isinstance(v10.CandidateRejected("fixed rejection"), v9.CandidateRejected)
    assert definition.VERSION == "managed-builder-v1" and definition.SYSTEM == v9.SYSTEM


def test_v2_initial_binding_stays_six_keys_with_no_credential(monkeypatch):
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-tool-decision-v10")
    original = {"message": "Public helper", "history": [], "baseline": None, "capabilities": None}
    messages = definition.initial_messages("default", "a" * 64, "b" * 32, "ADMIN", original)
    binding = json.loads(messages[0]["content"])
    assert set(binding) == {"protocol", "session_id", "turn_id", "definition_digest", "operator_role", "plan_input"}
    assert binding["plan_input"] == original
    assert binding["definition_digest"] == definition.definition_digest("default", "managed-builder-v2")
    assert len(definition.runtime_session_id(binding["session_id"])) == 40


def test_old_version_cannot_run_under_new_selector_before_assets(client, monkeypatch):
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-tool-decision-v10")
    old = db.AgentVersion(**definition.canonical_fields("default", "managed-builder-v1"))
    with pytest.raises(model_versions.ModelVersionError):
        client.portal.call(partial(model_versions.verify_execution, old))
