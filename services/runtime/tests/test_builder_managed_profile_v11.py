"""New execution identity is explicit; historical V10 remains immutable."""

import pytest

from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_profiles as profiles
from runtime.state import db


def test_v11_pins_new_contract_and_preserves_v10(monkeypatch):
    monkeypatch.setenv("BUILDER_MANAGED_MAX_WALL_SECONDS", "1800")
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-tool-decision-v19")
    assert (
        definition.definition_digest("default", "managed-builder-v10") == "2d4299b040749fd803a4a8d0f23dd6a429b69159d91ea34150ec0aaaa553d22b"
    )
    assert profiles.current().version == "managed-builder-v11"
    decision = profiles.current().decision
    fields = definition.canonical_fields("default")
    marker = fields["config"]["managed_builder"]
    assert marker["decision_policy"] == decision.POLICY == "builder-managed-tool-decision-v19"
    assert marker["tool_catalog_version"] == decision.TOOL_CATALOG_VERSION == "builder-managed-tool-catalog-v7"
    assert marker["execution_choice_version"] == decision.CHOICE_CONTRACT_VERSION == "builder-observed-execution-choices-v5"
    assert marker["decision_projection_version"] == decision.PROJECTION_VERSION == "builder-managed-tool-prompt-v10"
    assert marker["max_native_calls"] == profiles.native_call_limit("managed-builder-v11") == 8
    assert definition.matches(db.AgentVersion(**fields))
    assert definition.tool_definitions("managed-builder-v11") == decision.raw_tool_definitions()
    with pytest.raises(ValueError):
        profiles.for_execution("managed-builder-v10")


@pytest.mark.parametrize(
    "field,value",
    [
        ("tool_catalog_version", "builder-managed-tool-catalog-v6"),
        ("execution_choice_version", "builder-observed-execution-choices-v4"),
        ("decision_projection_version", "builder-managed-tool-prompt-v9"),
        ("max_native_calls", 9),
    ],
)
def test_v11_rejects_downgraded_or_relaxed_contract(monkeypatch, field, value):
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-tool-decision-v19")
    fields = definition.canonical_fields("default")
    fields["config"]["managed_builder"][field] = value
    assert not definition.matches(db.AgentVersion(**fields))
