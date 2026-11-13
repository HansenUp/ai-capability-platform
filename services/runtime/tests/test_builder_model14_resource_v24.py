"""Explicit capacity version, same official weights and unchanged quality gates."""
from copy import deepcopy

import pytest

from runtime.execution import builder_model14_resource_v20 as old
from runtime.execution import builder_model14_resource_v24 as v


def test_exact_resource_difference_and_assets_immutable():
    before, after = old.manifest(), v.manifest()
    assert after["files"] == before["files"]
    assert after["revision"] == before["revision"] and after["model_id"] == before["model_id"]
    assert after["parameters"] == before["parameters"] | {"context_tokens": 6144}
    assert before["parameters"]["context_tokens"] == 4096
    assert after["execution_budget"] == v.resource_contract()
    assert v.resource_contract() == old.resource_contract() | {
        "version": "builder14b-capacity6144-budget-v2", "context_tokens": 6144, "output_tokens": 512, "threads": 4}
    assert after["origin_manifest_digest"] == before["origin_manifest_digest"]
    assert after["manifest_digest"] != before["manifest_digest"]
    assert v.resource_contract_digest() != old.resource_contract_digest()
    copy = v.resource_contract()
    copy["context_tokens"] = 99999
    assert v.resource_contract()["context_tokens"] == 6144


@pytest.mark.parametrize("remaining,native", [(1800, 300), (100, 75)])
def test_original_phase_budgets_and_remaining_run_wall_clamp_unchanged(monkeypatch, remaining, native):
    clock = [100.0]
    monkeypatch.setattr(v, "_now", lambda: clock[0])
    budget = v.PhaseBudget(100.0, remaining)
    clock[0] = 125.0
    try:
        budget.begin_native()
        assert budget.evidence()["native_budget_seconds"] == native
        assert budget.evidence()["request_budget_seconds"] == min(360, remaining)
    finally:
        v.engine._thread_state.deadline = None


def test_manifest_loader_rejects_silent_parameters_changes(monkeypatch):
    expected = v.manifest()
    from pathlib import Path
    original = Path.read_text

    def replaced(path, *args, **kwargs):
        if path.name == "builder-planner-qwen14b-v24.json":
            import json
            value = deepcopy(expected)
            value["parameters"]["max_output_tokens"] = 1024
            return json.dumps(value)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", replaced)
    with pytest.raises(ValueError):
        v.manifest()
