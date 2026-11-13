"""Independent regression: Run model pins never leak across generator consumers/tasks."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

from ai_contract import DoneEvent, Event, TextEvent
from runtime import model_versions as mv
from runtime.loop import runner
from runtime.state.db import AgentVersion


@pytest.fixture
def scoped_runs(monkeypatch):
    pins = {
        alias: mv.ModelPin(
            alias=alias,
            provider_model="synthetic/model-20261101",
            provider_version="20261101",
            deployment_id="deployment-" + alias,
            route_sha256=letter * 64,
        )
        for alias, letter in [("one", "a"), ("two", "b")]
    }
    observed = []

    async def current_pin(alias):
        return pins[alias]

    async def forget(run_id):
        return None

    async def inner(run_id, agent, *args, **kwargs) -> AsyncIterator[Event]:
        for stage in range(3):
            await asyncio.sleep(0)
            body, headers = await mv.pinned_request(agent.model_alias, {"model": agent.model_alias, "messages": []})
            observed.append((run_id, stage, mv.request_evidence(agent.model_alias), body, headers))
            yield TextEvent(delta=str(stage))
        yield DoneEvent(run_id=run_id, stop_reason="end_turn")

    monkeypatch.setattr(mv, "current_pin", current_pin)
    monkeypatch.setattr(runner, "_drive", inner)
    monkeypatch.setattr(runner, "_forget_credential_if_terminal", forget)
    agents = {
        alias: AgentVersion(
            agent_id="scope-" + alias,
            version="1",
            tenant_id="scope-tenant",
            status="published",
            model_alias=alias,
            harness="litellm",
            config={"model_versions": {alias: pin.model_dump()}},
        )
        for alias, pin in pins.items()
    }
    return agents, pins, observed


def assert_unscoped():
    assert mv.request_evidence("outside") == {"status": "unscoped_development"}


async def test_driver_yield_does_not_leak_plan_into_consumer(scoped_runs):
    agents, pins, observed = scoped_runs
    driver = runner.drive("run-one", agents["one"], "human:scope", [])
    try:
        first = await anext(driver)
        assert isinstance(first, TextEvent)
        assert_unscoped()
        assert observed[0][2]["status"] == "locked"
        assert observed[0][3]["model"] == pins["one"].deployment_id
        assert observed[0][4]["X-Model-Version-Pin"] == pins["one"].route_sha256
    finally:
        await driver.aclose()
    assert_unscoped()


async def test_cross_task_close_has_no_foreign_context_token_reset(scoped_runs):
    agents, _, _ = scoped_runs
    driver = runner.drive("run-one", agents["one"], "human:scope", [])
    await anext(driver)
    assert_unscoped()
    await asyncio.create_task(driver.aclose())
    assert_unscoped()


async def test_next_task_reentry_reinstates_run_pin_and_restores_callers_plan(scoped_runs):
    agents, pins, observed = scoped_runs
    driver = runner.drive("run-one", agents["one"], "human:scope", [])
    try:
        await anext(driver)
        assert_unscoped()
        caller_plan = mv.ExecutionPlan("legacy_unverified", {})
        with mv.execution_scope(caller_plan):
            second = await asyncio.create_task(anext(driver))
            assert isinstance(second, TextEvent)
            assert mv.request_evidence("outside")["status"] == "legacy_unverified"
        assert_unscoped()
        assert len(observed) == 2
        assert all(entry[2]["status"] == "locked" for entry in observed)
        assert all(entry[3]["model"] == pins["one"].deployment_id for entry in observed)
    finally:
        await asyncio.create_task(driver.aclose())
    assert_unscoped()


async def test_concurrent_runs_keep_each_deployment_and_do_not_contaminate_consumer(scoped_runs):
    agents, pins, observed = scoped_runs

    async def consume(alias):
        driver = runner.drive("run-" + alias, agents[alias], "human:scope", [])
        try:
            async for event in driver:
                assert_unscoped()
                assert isinstance(event, TextEvent | DoneEvent)
                await asyncio.sleep(0)
        finally:
            await driver.aclose()
        assert_unscoped()

    await asyncio.gather(consume("one"), consume("two"))
    assert len(observed) == 6
    for run_id, _, evidence, body, headers in observed:
        alias = run_id.removeprefix("run-")
        assert evidence["status"] == "locked" and evidence["pin"]["alias"] == alias
        assert body["model"] == pins[alias].deployment_id
        assert headers["X-Model-Version-Pin"] == pins[alias].route_sha256
    assert_unscoped()


@pytest.mark.parametrize("harness", ["stdio", "unclassified-native"])
async def test_unclassified_native_path_cannot_receive_mock_version_exemption(monkeypatch, harness):
    monkeypatch.setattr(runner.registry, "get", lambda name: object())
    monkeypatch.delenv("RUNTIME_ALLOW_LEGACY_MODEL_VERSION", raising=False)
    agent = AgentVersion(agent_id="opaque", version="1", model_alias="mutable-stable", harness=harness, config={})
    with pytest.raises(mv.ModelVersionError, match="no verified"):
        await mv.validate_publish(agent)
    with pytest.raises(mv.ModelVersionError, match="legacy"):
        await mv.verify_execution(agent)
    assert mv.inventory_status(agent) == "legacy_unverified" and agent.config == {}


@pytest.mark.parametrize(
    "model,version", [("synthetic/concrete", "latest"), ("synthetic/model-stable", "20261101"), ("synthetic/concrete", "default")]
)
def test_obviously_mutable_provider_labels_cannot_be_attested_as_immutable(model, version):
    from pydantic import ValidationError
    from test_r2_model_versions import _guard

    with pytest.raises(ValidationError):
        mv.ModelPin(
            alias="release", provider_model=model, provider_version=version, deployment_id="versioned-deployment", route_sha256="a" * 64
        )
    with pytest.raises(_guard.VersionConflict, match="mutable"):
        _guard.AtomicModelRoutes().register("release", "versioned-deployment", model, version)
