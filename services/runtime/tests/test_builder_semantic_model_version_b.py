"""Protected semantic model-version boundaries; no native/provider calls."""
from copy import deepcopy
from dataclasses import replace

import pytest

from runtime import model_versions
from runtime.api import auth
from runtime.config import settings
from runtime.execution import builder_semantic_managed_v1 as semantic
from runtime.state.db import AgentVersion


@pytest.fixture
def configured(monkeypatch):
    declaration = {"base_url": "http://127.0.0.1:9/v1", "requested_model": "synthetic-remote",
        "expected_response_model": "synthetic-response", "identity_kind": "mutable_remote_declaration",
        "max_output_tokens": 512}
    monkeypatch.setattr(semantic, "provider_binding", lambda protocol="builder-semantic-extract-v5": {**deepcopy(declaration), **(
        {"tool_choice": {"type": "function", "function": {"name": "record_semantic_extraction_v9"}}}
        if protocol == "builder-semantic-extract-v9" else {})})
    monkeypatch.setenv("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION", "1")
    monkeypatch.delenv("RUNTIME_ALLOW_LEGACY_MODEL_VERSION", raising=False)
    cfg = replace(settings, runtime_env="dev", auth_required=True)
    monkeypatch.setattr(auth, "settings", cfg)
    return cfg, declaration


def agent(phase, protocol="builder-semantic-extract-v5"):
    return AgentVersion(**semantic.canonical_fields("synthetic", phase, protocol), status="draft", rollout_percent=0, skills_lock=[])


@pytest.mark.parametrize("protocol", ["builder-semantic-extract-v5", "builder-semantic-extract-v6", "builder-semantic-extract-v7",
                                     "builder-semantic-extract-v8",
                                     "builder-semantic-extract-v9"])
async def test_canonical_planning_is_explicit_mutable_synthetic_not_local_lock(configured, protocol):
    cfg, declaration = configured
    version = agent("planning", protocol)
    plan = await model_versions.verify_execution(version, cfg=cfg)
    assert plan.status == "managed_remote_synthetic" and plan.pins == {}
    evidence = plan.local_evidence
    assert evidence["identity_kind"] == "mutable_remote_declaration"
    expected = {**declaration, **({"tool_choice": {"type": "function", "function": {"name": "record_semantic_extraction_v9"}}}
        if protocol == "builder-semantic-extract-v9" else {})}
    assert evidence["provider_declaration"] == expected
    assert evidence["provider_gateway_pin"] is False and evidence["production_release_eligible"] is False
    assert evidence["qualification"] == "NOT_QUALIFIED"
    assert not {"revision", "model_manifest_digest", "local_manifest"}.intersection(evidence)
    with model_versions.execution_scope(plan):
        request = model_versions.request_evidence(version.model_alias)
    assert request["status"] == "managed_remote_synthetic" and request["pin"] is None
    assert "remote_declaration" in request and "local_manifest" not in request


@pytest.mark.parametrize("protocol", ["builder-semantic-extract-v5", "builder-semantic-extract-v6", "builder-semantic-extract-v7",
                                     "builder-semantic-extract-v8",
                                     "builder-semantic-extract-v9"])
async def test_confirmation_profile_declares_no_model_call(configured, protocol):
    cfg, _ = configured
    version = agent("confirmation", protocol)
    plan = await model_versions.verify_execution(version, cfg=cfg)
    assert plan.local_evidence["phase"] == "confirmation"
    assert plan.local_evidence["model_called"] is False
    assert plan.local_evidence["provider_declaration"] is None
    with model_versions.execution_scope(plan):
        request = model_versions.request_evidence(version.model_alias)
    assert "local_manifest" not in request and request["pin"] is None


@pytest.mark.parametrize("phase", ["planning", "confirmation"])
@pytest.mark.parametrize("mutation", ["config", "alias", "version", "harness", "tenant", "tools", "pin"])
async def test_noncanonical_semantic_profile_cannot_escape_into_legacy_model_path(configured, phase, mutation, monkeypatch):
    cfg, _ = configured
    version = agent(phase)
    if mutation == "config":
        version.config = {**version.config, "new_marker": True}
    elif mutation == "alias":
        version.model_alias = "default-chat"
    elif mutation == "version":
        version.version = "managed-builder-v1"
    elif mutation == "harness":
        version.harness = "mock"
    elif mutation == "tenant":
        version.tenant_id = "other"
    elif mutation == "tools":
        version.config = {**version.config, "tools": ["confirm"]}
    else:
        version.config = {**version.config, "model_versions": {"alias": {"mutable": True}}}
    monkeypatch.setenv("RUNTIME_ALLOW_LEGACY_MODEL_VERSION", "1")
    with pytest.raises(model_versions.ModelVersionError):
        await model_versions.verify_execution(version, cfg=cfg)


@pytest.mark.parametrize("phase", ["planning", "confirmation"])
@pytest.mark.parametrize("disabled", ["auth", "production", "gate", "legacy_only"])
async def test_explicit_environment_and_auth_are_required_even_with_legacy_flag(configured, phase, disabled, monkeypatch):
    cfg, _ = configured
    version = agent(phase)
    if disabled == "auth":
        cfg = replace(cfg, auth_required=False)
    elif disabled == "production":
        cfg = replace(cfg, runtime_env="prod")
    elif disabled in {"gate", "legacy_only"}:
        monkeypatch.setenv("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION", "0")
    if disabled == "legacy_only":
        monkeypatch.setenv("RUNTIME_ALLOW_LEGACY_MODEL_VERSION", "1")
    monkeypatch.setattr(auth, "settings", cfg)
    with pytest.raises(model_versions.ModelVersionError):
        await model_versions.verify_execution(version, cfg=cfg)


@pytest.mark.parametrize("phase", ["planning", "confirmation"])
async def test_canonical_semantic_profile_does_not_bypass_atomic_model_release_gate(configured, phase):
    version = agent(phase)
    with pytest.raises(model_versions.ModelVersionError):
        await model_versions.validate_publish(version)
