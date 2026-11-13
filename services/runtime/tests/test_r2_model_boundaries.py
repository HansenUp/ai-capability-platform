"""Strict new-release boundaries; unknown engines and mutable labels fail closed."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from test_r2_model_versions import _guard

from runtime import model_versions
from runtime.state.db import AgentVersion


@pytest.mark.parametrize("harness", ["stdio", "unregistered-native"])
async def test_unknown_engine_cannot_claim_model_free_release_or_execution(harness, monkeypatch):
    monkeypatch.delenv("RUNTIME_ALLOW_LEGACY_MODEL_VERSION", raising=False)
    agent = AgentVersion(agent_id="unknown", version="1", tenant_id="default", harness=harness, model_alias="mutable-stable", config={})
    with pytest.raises(model_versions.ModelVersionError):
        await model_versions.validate_publish(agent)
    with pytest.raises(model_versions.ModelVersionError):
        await model_versions.verify_execution(agent)
    assert model_versions.inventory_status(agent) == "legacy_unverified"


async def test_model_free_scope_cannot_silently_make_real_summary_request():
    with model_versions.execution_scope(model_versions.ExecutionPlan("not_applicable", {})):
        with pytest.raises(model_versions.ModelVersionError, match="model-free"):
            await model_versions.pinned_request("summary", {"model": "summary", "messages": []})


@pytest.mark.parametrize("label", ["latest", "stable", "default", "provider/model-latest", "rolling", "main"])
def test_mutable_provider_labels_rejected_by_pin_and_reference_guard(label):
    pin = {
        "alias": "a",
        "provider_model": "synthetic/model-20261101",
        "provider_version": label,
        "deployment_id": "immutable-1",
        "route_sha256": "a" * 64,
    }
    with pytest.raises(ValidationError):
        model_versions.ModelPin.model_validate(pin)
    with pytest.raises(_guard.VersionConflict):
        _guard.AtomicModelRoutes().register("a", "immutable-1", "synthetic/model-20261101", label)


async def test_request_revalidates_its_own_gateway_client_before_any_completion():
    import httpx

    from runtime.llm.client import LLMClient, LLMError

    expected = model_versions.ModelPin(
        alias="a", provider_model="synthetic/model-v1", provider_version="version-1", deployment_id="deployment-one", route_sha256="a" * 64
    )
    seen = []

    def own_gateway(request):
        seen.append(request.url.path)
        assert request.url.path == "/model/info", "drifting destination must be rejected before POST"
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "model_name": "a",
                        "litellm_params": {"model": "synthetic/model-v2"},
                        "model_info": {
                            "id": "deployment-two",
                            "platform_version": {
                                "protocol": "atomic-model-version-v1",
                                "immutable": True,
                                "deployment_id": "deployment-two",
                                "provider_version": "version-2",
                                "route_sha256": "b" * 64,
                            },
                        },
                    }
                ]
            },
        )

    client = LLMClient(transport=httpx.MockTransport(own_gateway))
    with model_versions.execution_scope(model_versions.ExecutionPlan("locked", {"a": expected})):
        with pytest.raises(LLMError, match="changed before completion"):
            await client._pinned_request("a", {"model": "a", "messages": []})
    assert seen == ["/model/info"]
