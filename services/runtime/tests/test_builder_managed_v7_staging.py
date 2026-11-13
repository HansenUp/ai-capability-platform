"""Opt-in isolated staging tests. Original live source is never patched by tests."""

import importlib.util
import os
from pathlib import Path

import pytest

if os.environ.get("BUILDER_V7_STAGING_TEST") != "1":
    pytest.skip("Unapplied V7 staging candidate, not an active registered profile", allow_module_level=True)

from fastapi import HTTPException

from console_api import builder_managed_tools as tools
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_profiles as profiles

BASE = Path(__file__).resolve().parents[3] / "docs/evidence/mainline-8h-round2-20261108/v7-core-staging-b"
spec = importlib.util.spec_from_file_location("v7_runner_exercise", BASE / "staged_runner_exercise.py")
exercise = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exercise)


@pytest.mark.parametrize(
    "scenario",
    [
        "rejected_then_corrected",
        "two_valid",
        "stale_finish",
        "cancel_after_decision",
        "revoke_after_decision",
        "budget_finish_eight",
        "budget_nine_blocked",
        "rag_structured",
    ],
)
def test_v7_real_runner_scripted_guards(client, monkeypatch, scenario):
    exercise.test_real_runner_pure_rejection_feedback_then_new_intent_candidate_finish(client, monkeypatch, "managed-builder-v7", scenario)


def test_actual_v7_tools_have_explicit_generation_selector_and_static_pins(monkeypatch):
    monkeypatch.setenv("BUILDER_MANAGED_MAX_WALL_SECONDS", "1800")
    value = definition.canonical_fields("test-v7", "managed-builder-v7")
    module = profiles.by_version("managed-builder-v7").decision
    config = value["config"]["managed_builder"]
    assert config["max_native_calls"] == 8
    assert config["tool_catalog_version"] == "builder-managed-tool-catalog-v3"
    assert config["tool_catalog_digest"] == module.tool_catalog_digest()
    assert config["execution_choice_version"] == "builder-observed-execution-choices-v2"
    assert config["execution_choice_contract_digest"] == module.choice_contract_digest()
    toolspec = next(x for x in definition.tool_specs("managed-builder-v7") if x.name == "discover_rag")
    assert set(toolspec.input_schema["required"]) == {"query", "generation"}


@pytest.mark.parametrize("generation", ["legacy", "structured_v2"])
def test_console_requires_actual_v7_binding_for_new_discovery_args(generation):
    value = {"name": "discover_rag", "arguments": {"query": "source.txt", "generation": generation}}
    assert tools.checked_call(value, preliminary=True)[1]["generation"] == generation
    assert tools.checked_call(value, managed_version="managed-builder-v7")[1]["generation"] == generation
    for version in [None, "managed-builder-v1", "managed-builder-v6"]:
        with pytest.raises(HTTPException):
            tools.checked_call(value, managed_version=version)
    with pytest.raises(HTTPException):
        tools.checked_call({"name": "discover_rag", "arguments": {"query": "source.txt"}}, managed_version="managed-builder-v7")


@pytest.mark.parametrize("version,expected", [
    ("managed-builder-v1","049c98106525efe9846c428de65b52d02866dcf1adf27ec6cc8a3230d9e75977"),
    ("managed-builder-v2","69dca70d3fc84b317f3f2661a73038b4b93e225f5e8c31218c37c9b75a43faf1"),
    ("managed-builder-v3","5cd215430bba3cbe08b7a606806e01fcaa5fb66182910bb8774f15a15fee7f1e"),
    ("managed-builder-v4","9b1228cca7bfbc337694c64c011bba456aace25b78edbaa08ad8f97cf8cfb0d2"),
    ("managed-builder-v5","14f81cd2b2c8b60ee04e84cba6224a1bcd0db819121a62db97be5745abe58bf8"),
    ("managed-builder-v6","6a52bdab407038b243cf56fd8a71da247dfde2320afdf8d663924b187e6c029b"),
])
def test_all_six_historical_definitions_stay_exact(monkeypatch, version, expected):
    monkeypatch.setenv("BUILDER_MANAGED_MAX_WALL_SECONDS", "1800")
    assert definition.definition_digest("default", version) == expected
