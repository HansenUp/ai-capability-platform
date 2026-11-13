"""New explicit resource identity; older planner and target versions stay unchanged."""

import pytest

from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_profiles as profiles
from runtime.state import db


def test_v13_resource_pins_and_old_v12_identity(monkeypatch):
    monkeypatch.setenv("BUILDER_MANAGED_MAX_WALL_SECONDS", "1800")
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-tool-decision-v21")
    assert (
        definition.definition_digest("default", "managed-builder-v12") == "0078106b2dfd4fa2dc83638d067e32705fde6cc70979067cfe863a430e0dc0b9"
    )
    assert definition.resource_pins("managed-builder-v11") == {}
    assert profiles.current().version == "managed-builder-v13"
    fields = definition.canonical_fields("default")
    marker = fields["config"]["managed_builder"]
    pins = definition.resource_pins("managed-builder-v13")
    assert pins["planner_manifest_digest"] == "bb1403251f973ae203327befe5d940d8d8ec296d1a7040aa10935f2ffcdcb25e"
    assert pins["planner_resource_contract_digest"] == "1b26c06ed9794b48b721f136c1a461fa5a61430138cf20349729770f5757c5d4"
    assert all(marker[key] == value for key, value in pins.items())
    assert marker["decision_policy"] == "builder-managed-tool-decision-v21"
    assert marker["max_native_calls"] == profiles.native_call_limit("managed-builder-v13") == 8
    assert fields["config"]["budget"]["max_wall_s"] == 1800
    assert definition.matches(db.AgentVersion(**fields))
    with pytest.raises(ValueError):
        profiles.for_execution("managed-builder-v11")


@pytest.mark.parametrize("key", ["planner_manifest_digest", "planner_resource_contract_digest"])
def test_v13_missing_or_tampered_resource_pin_is_rejected(monkeypatch, key):
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-tool-decision-v21")
    fields = definition.canonical_fields("default")
    fields["config"]["managed_builder"][key] = "a" * 64
    assert not definition.matches(db.AgentVersion(**fields))
    fields["config"]["managed_builder"].pop(key)
    assert not definition.matches(db.AgentVersion(**fields))


def test_v13_resource_helper_cannot_be_silently_treated_as_legacy(monkeypatch):
    from types import SimpleNamespace

    current = profiles.by_version("managed-builder-v13").decision
    monkeypatch.setattr(current, "builder_model14", SimpleNamespace())
    with pytest.raises(ValueError, match="resource contract identity missing"):
        definition.resource_pins("managed-builder-v13")
