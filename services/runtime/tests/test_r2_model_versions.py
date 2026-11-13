"""No paid model calls: real Runtime entry + local atomic deployment guard."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from runtime import llm
from runtime import model_versions as mv
from runtime.state.db import AgentVersion

_spec = importlib.util.spec_from_file_location(
    "r2_atomic_reference", Path(__file__).resolve().parents[3] / "services/model-gateway/version_contract.py"
)
assert _spec and _spec.loader
_guard = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _guard
_spec.loader.exec_module(_guard)
ALIAS = "release-model"


class Gateway:
    def __init__(self):
        self.routes = _guard.AtomicModelRoutes()
        self.routes.register(ALIAS, "deployment-v1", "synthetic/model-20261101", "20261101")
        self.gets = 0
        self.posts: list[dict[str, Any]] = []
        self.effects: list[str] = []
        self.race = False
        self.withdraw = False
        self.manifest: Any = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/model/info":
            self.gets += 1
            info = self.manifest if self.manifest is not None else self.routes.model_info()
            return httpx.Response(200, json=info)
        body = json.loads(request.content)
        self.posts.append(body)
        if self.race:
            self.routes.register(ALIAS, "deployment-v2", "synthetic/model-20261102", "20261102")
        if self.withdraw:
            self.routes.withdraw("deployment-v1")
        try:
            deployment = self.routes.capture(
                body, request.headers.get("X-Model-Version-Pin"), request.headers.get("X-Model-Version-Protocol")
            )
        except _guard.VersionConflict:
            return httpx.Response(409, json={"error": "pin rejected before provider call"})
        self.effects.append(deployment.provider_model)
        response = {"model": deployment.provider_model, "choices": [{"message": {"content": "synthetic"}, "finish_reason": "stop"}]}
        if body.get("stream"):
            response["choices"] = [{"delta": {"content": "synthetic"}, "finish_reason": "stop"}]
            return httpx.Response(200, text="data: " + json.dumps(response) + "\n\ndata: [DONE]\n\n")
        return httpx.Response(200, json=response)


@pytest.fixture
def gateway():
    gateway = Gateway()
    llm.set_transport_for_tests(httpx.MockTransport(gateway.handle), max_retries=0)
    try:
        yield gateway
    finally:
        llm.set_transport_for_tests(None)


def agent(config=None, harness="litellm"):
    return AgentVersion(
        agent_id="model-test", version="1", tenant_id="default", status="published", model_alias=ALIAS, harness=harness, config=config or {}
    )


async def locked_agent():
    pin = await mv.current_pin(ALIAS)
    return agent({"model_versions": {ALIAS: pin.model_dump()}}), pin


async def test_new_real_publish_requires_pin_even_in_dev_and_alias_checks_disabled(gateway, client, monkeypatch):
    from runtime.api import admin

    monkeypatch.setattr(admin, "settings", dataclasses.replace(admin.settings, publish_check_model_alias=False))
    aid = "real-pin-" + uuid.uuid4().hex[:10]
    assert (
        client.post("/admin/agents", json={"agent_id": aid, "version": "1", "harness": "litellm", "model_alias": ALIAS}).status_code == 201
    )
    response = client.post(f"/admin/agents/{aid}/versions/1/publish", json={"eval_passed": True})
    assert response.status_code == 409 and "pin" in response.json()["detail"]
    pin = (await mv.current_pin(ALIAS)).model_dump()
    assert (
        client.post(
            "/admin/agents",
            json={"agent_id": aid, "version": "1", "harness": "litellm", "model_alias": ALIAS, "config": {"model_versions": {ALIAS: pin}}},
        ).status_code
        == 201
    )
    assert client.post(f"/admin/agents/{aid}/versions/1/publish", json={"eval_passed": True}).status_code == 200
    assert not gateway.posts


async def test_mock_publish_without_pin_still_works_and_is_not_a_model_version_claim():
    plan = await mv.validate_publish(agent(harness="mock"))
    assert plan.status == "not_applicable" and plan.pins == {}


@pytest.mark.parametrize("change", ["stock", "boolean", "protocol", "duplicate", "missing_id", "invalid_hash"])
async def test_stock_gateway_labels_or_ambiguous_metadata_cannot_authorize_release(gateway, change):
    info = gateway.routes.model_info()
    row = info["data"][0]
    if change == "stock":
        row["model_info"].pop("platform_version")
    elif change == "boolean":
        row["model_info"]["platform_version"]["immutable"] = 1
    elif change == "protocol":
        row["model_info"]["platform_version"]["protocol"] = "alias-label-only"
    elif change == "duplicate":
        info["data"].append(row)
    elif change == "missing_id":
        row["model_info"].pop("id")
    else:
        row["model_info"]["platform_version"]["route_sha256"] = "not-a-hash"
    gateway.manifest = info
    with pytest.raises(mv.ModelVersionError):
        await mv.current_pin(ALIAS)
    assert not gateway.posts


async def test_per_request_deployment_and_digest_enforced_for_chat_and_stream(gateway):
    av, pin = await locked_agent()
    plan = await mv.verify_execution(av)
    with mv.execution_scope(plan):
        result = await llm.get_client().chat(
            ALIAS, [{"role": "user", "content": "local"}], extra={"disable_fallbacks": False, "fallbacks": ["mutable"]}
        )
        chunks = [chunk async for chunk in llm.get_client().stream_chat(ALIAS, [{"role": "user", "content": "local"}])]
    assert result.model == pin.provider_model and any(chunk.delta == "synthetic" for chunk in chunks)
    assert gateway.effects == [pin.provider_model, pin.provider_model]
    assert all(
        body["model"] == pin.deployment_id and body["disable_fallbacks"] is True and body["fallbacks"] == [] for body in gateway.posts
    )
    assert gateway.gets >= 4  # No TTL alias cache may hide version changes.


async def test_route_drift_after_release_blocks_before_completion(gateway):
    av, _ = await locked_agent()
    plan = await mv.verify_execution(av)
    gateway.routes.register(ALIAS, "deployment-v2", "synthetic/model-20261102", "20261102")
    with mv.execution_scope(plan), pytest.raises(llm.LLMError, match="changed"):
        await llm.get_client().chat(ALIAS, [])
    assert not gateway.posts and not gateway.effects
    with pytest.raises(mv.ModelVersionError, match="drift"):
        await mv.verify_execution(av)


async def test_alias_change_between_check_and_completion_cannot_change_captured_deployment(gateway):
    av, pin = await locked_agent()
    plan = await mv.verify_execution(av)
    gateway.race = True
    with mv.execution_scope(plan):
        result = await llm.get_client().chat(ALIAS, [])
    assert result.model == pin.provider_model
    assert gateway.effects == [pin.provider_model]


async def test_withdrawal_at_admission_never_calls_provider_or_retries(gateway):
    av, _ = await locked_agent()
    plan = await mv.verify_execution(av)
    gateway.withdraw = True
    with mv.execution_scope(plan), pytest.raises(llm.LLMError) as exc:
        await llm.get_client().chat(ALIAS, [])
    assert exc.value.status_code == 409 and not exc.value.retryable
    assert len(gateway.posts) == 1 and not gateway.effects


async def test_deployment_id_cannot_be_reused_for_different_weights(gateway):
    with pytest.raises(_guard.VersionConflict):
        gateway.routes.register(ALIAS, "deployment-v1", "synthetic/model-other", "other")


async def test_summary_calls_need_their_own_pin_and_cannot_override_route(gateway):
    av, _ = await locked_agent()
    with pytest.raises(mv.ModelVersionError, match="every real model"):
        await mv.validate_publish(av, ["summary-unpinned"])
    plan = await mv.verify_execution(av)
    with mv.execution_scope(plan):
        with pytest.raises(llm.LLMError, match="not part"):
            await llm.get_client().chat("summary-unpinned", [])
        with pytest.raises(llm.LLMError, match="override"):
            await llm.get_client().chat(ALIAS, [], extra={"api_base": "https://not-allowed.example"})
        with pytest.raises(llm.LLMError, match="unverified"):
            await llm.get_client().chat(ALIAS, [], extra={"content_policy_fallbacks": [{"model": "mutable"}]})
    assert not gateway.posts


async def test_legacy_profile_explicit_dev_only_no_mutation(monkeypatch):
    av = agent()
    original = dict(av.config)
    monkeypatch.delenv("RUNTIME_ALLOW_LEGACY_MODEL_VERSION", raising=False)
    with pytest.raises(mv.ModelVersionError, match="legacy"):
        await mv.verify_execution(av)
    monkeypatch.setenv("RUNTIME_ALLOW_LEGACY_MODEL_VERSION", "1")
    assert (await mv.verify_execution(av, cfg=dataclasses.replace(mv.settings, runtime_env="dev"))).status == "legacy_unverified"
    with pytest.raises(mv.ModelVersionError, match="legacy"):
        await mv.verify_execution(av, cfg=dataclasses.replace(mv.settings, runtime_env="prod"))
    assert av.config == original and av.model_resolved is None
    assert mv.inventory_status(av) == "legacy_unverified"


async def test_unverified_external_harness_cannot_claim_pin(gateway):
    av, _ = await locked_agent()
    av.harness = "claude-sdk"
    with pytest.raises(mv.ModelVersionError, match="no verified"):
        await mv.validate_publish(av)


async def test_scope_reset_and_request_isolation(gateway):
    av, _ = await locked_agent()
    plan = await mv.verify_execution(av)
    with mv.execution_scope(plan):
        with pytest.raises(llm.LLMError):
            await llm.get_client().chat("not-locked", [])
    # This client is also used by non-Run development probes; no previous Run pin leaks.
    body, headers = await mv.pinned_request("not-locked", {"model": "not-locked"})
    assert body == {"model": "not-locked"} and headers == {}


async def test_gateway_route_parameters_are_also_bound_and_cannot_be_mutated(gateway):
    first = gateway.routes.register("other", "with-route", "synthetic/versioned", "v1", provider_route={"api_base": "http://127.0.0.1:1"})
    with pytest.raises(_guard.VersionConflict):
        gateway.routes.register("other", "with-route", "synthetic/versioned", "v1", provider_route={"api_base": "http://127.0.0.1:2"})
    assert first.provider_route_json == '{"api_base":"http://127.0.0.1:1"}'


async def test_gateway_unavailable_cannot_freeze_a_model(monkeypatch):
    async def unavailable(request):
        return httpx.Response(503, json={"error": "unavailable"})

    llm.set_transport_for_tests(httpx.MockTransport(unavailable), max_retries=0)
    try:
        with pytest.raises(mv.ModelVersionError, match="cannot verify"):
            await mv.current_pin(ALIAS)
    finally:
        llm.set_transport_for_tests(None)


def test_inventory_reads_legacy_snapshot_without_backfill(client):
    from runtime.state.db import SessionLocal

    aid = "legacy-version-" + uuid.uuid4().hex[:10]

    async def seed():
        async with SessionLocal() as session:
            row = agent()
            row.agent_id = aid
            row.model_resolved = "old-diagnostic-model"
            session.add(row)
            await session.commit()

    client.portal.call(seed)
    response = client.get("/admin/model-version-inventory")
    assert response.status_code == 200 and response.json()["mutated"] is False
    item = next(row for row in response.json()["items"] if row["agent_id"] == aid)
    assert item["version_status"] == "legacy_unverified"

    async def read():
        from sqlalchemy import select

        async with SessionLocal() as session:
            row = await session.scalar(select(AgentVersion).where(AgentVersion.agent_id == aid))
            assert row.config == {} and row.model_resolved == "old-diagnostic-model"

    client.portal.call(read)
