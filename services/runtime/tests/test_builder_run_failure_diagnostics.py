"""Owned actual RunInput diagnostics; original Runner failure, zero inference."""

import asyncio
import json
import stat

import pytest
from sqlalchemy import select
from test_builder_local_diagnostics import configured as configured
from test_builder_managed_runs_api import environment as environment
from test_builder_managed_runs_api import signed, start_body

from runtime.api import builder_managed_runs as api
from runtime.execution import builder_local_diagnostics as local
from runtime.execution import builder_run_failure_diagnostics as diag
from runtime.loop import runner
from runtime.state import db

ORIGINAL_DRIVE = runner.drive


def admitted(environment, monkeypatch):
    async def no_execution(*args, **kwargs):
        if False:
            yield None

    monkeypatch.setattr(api.runner, "drive", no_execution)
    packet = start_body(environment)
    result = environment[0].post("/v1/builder/managed-runs", json=packet, headers=signed(packet, environment))
    assert result.status_code == 200, result.text
    return packet


@pytest.mark.parametrize(
    "stage",
    [
        "execution_model_verify",
        "harness_authorization",
        "harness_build_input",
        "harness_native",
        "harness_post_authorization",
        "harness_response",
    ],
)
def test_real_owned_db_scope_safe_record(environment, configured, monkeypatch, stage):
    packet = admitted(environment, monkeypatch)
    rid = packet["run_id"]
    tenant = environment[2]

    async def exercise():
        with local.verified_request_scope(tenant_id=tenant, subject="human:alice", scope_id="a" * 64):
            async with diag.owned_run_scope(rid, subject="human:alice", tenant_id=tenant):
                diag.checkpoint(rid, stage)
                name = diag.capture(rid, ValueError("Bearer do-not-persist private-prompt private-path"))
        return name

    name = environment[0].portal.call(exercise)
    record = json.loads((configured / name).read_text())
    assert record["run_id"] == rid and record["failure_stage"] == stage
    assert record["definition_digest"] == packet["binding"]["definition_digest"]
    assert record["native_output_recorded"] is False
    assert record["native_output_availability"] == ("not_requested_at_stage" if stage in diag._BEFORE_NATIVE else "not_collected")
    text = (configured / name).read_text()
    assert "private-prompt" not in text and "do-not-persist" not in text
    assert not {"plan_input", "prompt", "headers", "token", "native_untrusted_text", "raw_output_sha256"} & set(record)
    assert stat.S_IMODE((configured / name).stat().st_mode) == 0o600


@pytest.mark.parametrize("mutation", ["other_human", "other_tenant", "fingerprint", "created_subject", "canonical_agent"])
def test_real_db_foreign_or_tampered_run_cannot_establish_diagnostic_scope(environment, configured, monkeypatch, mutation):
    packet = admitted(environment, monkeypatch)
    rid = packet["run_id"]
    tenant = environment[2]

    async def exercise():
        async with db.SessionLocal() as s:
            if mutation == "fingerprint":
                (await s.get(db.RunInput, rid)).fingerprint = "f" * 64
            elif mutation == "created_subject":
                row = await s.get(db.RunEventRow, (rid, 1))
                row.payload = row.payload | {"subject": "human:other"}
            elif mutation == "canonical_agent":
                run = await s.get(db.Run, rid)
                agent = await s.scalar(
                    select(db.AgentVersion).where(
                        db.AgentVersion.agent_id == run.agent_id,
                        db.AgentVersion.version == run.agent_version,
                        db.AgentVersion.tenant_id == run.tenant_id,
                    )
                )
                agent.system_prompt = "not canonical"
            await s.commit()
        subject = "human:other" if mutation == "other_human" else "human:alice"
        actual_tenant = "other" if mutation == "other_tenant" else tenant
        with local.verified_request_scope(tenant_id=tenant, subject="human:alice", scope_id="a" * 64):
            async with diag.owned_run_scope(rid, subject=subject, tenant_id=actual_tenant):
                assert diag.capture(rid, ValueError("private"), stage="execution_model_verify") is None

    environment[0].portal.call(exercise)
    assert not list(configured.glob("builder-failure-*.json")) if configured.exists() else True


def test_cancel_is_not_failure_and_context_resets(environment, configured, monkeypatch):
    packet = admitted(environment, monkeypatch)
    rid = packet["run_id"]
    tenant = environment[2]

    async def exercise():
        with local.verified_request_scope(tenant_id=tenant, subject="human:alice", scope_id="a" * 64):
            async with diag.owned_run_scope(rid, subject="human:alice", tenant_id=tenant):
                assert diag.capture(rid, asyncio.CancelledError(), stage="harness_native") is None
                assert diag.capture("run_other", ValueError("private"), stage="harness_native") is None
            assert diag.capture(rid, ValueError("private"), stage="harness_native") is None

    environment[0].portal.call(exercise)
    assert not list(configured.glob("builder-failure-*.json")) if configured.exists() else True


def test_original_runner_empty_model_root_rejects_before_native_with_owned_record(environment, configured, monkeypatch, tmp_path):
    packet = start_body(environment)
    rid = packet["run_id"]
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL_ROOT", str(tmp_path / "empty"))
    monkeypatch.setattr(api.runner, "drive", ORIGINAL_DRIVE)
    response = environment[0].post("/v1/builder/managed-runs", json=packet, headers=signed(packet, environment))
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "failed"
    assert not environment[-1]  # API fixture's scripted driver was not consumed.
    records = [json.loads(p.read_text()) for p in configured.glob("builder-failure-*.json")]
    assert len(records) == 1
    record = records[0]
    assert record["failure_stage"] == "execution_model_verify" and record["run_id"] == rid
    assert record["native_output_availability"] == "not_requested_at_stage"

    async def actual():
        async with db.SessionLocal() as session:
            events = (await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == rid))).all()
            assert not any(e.type in {"model.request", "model.response", "tool.requested"} for e in events)

    environment[0].portal.call(actual)


async def test_diagnostic_db_failure_best_effort_but_cancellation_propagates(configured, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError

    from runtime.execution import builder_managed_bridge as bridge

    async def fail(*args, **kwargs):
        raise SQLAlchemyError("private database details")

    monkeypatch.setattr(bridge, "load_binding", fail)
    with local.verified_request_scope(tenant_id="default", subject="human:alice", scope_id="a" * 64):
        async with diag.owned_run_scope("run_synthetic", subject="human:alice", tenant_id="default"):
            assert diag.capture("run_synthetic", ValueError("private"), stage="harness_native") is None

        async def cancelled(*args, **kwargs):
            raise asyncio.CancelledError()

        monkeypatch.setattr(bridge, "load_binding", cancelled)
        with pytest.raises(asyncio.CancelledError):
            async with diag.owned_run_scope("run_synthetic", subject="human:alice", tenant_id="default"):
                pytest.fail("cancelled setup must not yield")
    assert not list(configured.glob("builder-failure-*.json"))


@pytest.mark.parametrize("cancelled", [False, True])
def test_owned_scope_uncaught_http_keeps_original_identity_and_cancel_is_not_failure(environment, configured, monkeypatch, cancelled):
    from fastapi import HTTPException

    packet = admitted(environment, monkeypatch)
    rid = packet["run_id"]
    tenant = environment[2]
    error = asyncio.CancelledError() if cancelled else HTTPException(403, "private upstream secret")

    async def exercise():
        with local.verified_request_scope(tenant_id=tenant, subject="human:alice", scope_id="a" * 64):
            with pytest.raises(type(error)) as got:
                async with diag.owned_run_scope(rid, subject="human:alice", tenant_id=tenant):
                    diag.checkpoint(rid, "harness_authorization")
                    raise error
            assert got.value is error

    environment[0].portal.call(exercise)
    records = list(configured.glob("builder-failure-*.json"))
    assert len(records) == (0 if cancelled else 1)
    if records:
        value = json.loads(records[0].read_text())
        assert value["error_kind"] == "authorization_rejected" and "private upstream" not in records[0].read_text()


async def test_default_off_and_missing_scope_do_not_load_run(configured, monkeypatch):
    from runtime.execution import builder_managed_bridge as bridge

    async def forbidden(*args, **kwargs):
        pytest.fail("No unverified diagnostic DB access")

    monkeypatch.setattr(bridge, "load_binding", forbidden)
    async with diag.owned_run_scope("run_synthetic", subject="human:alice", tenant_id="default"):
        assert diag.capture_current(ValueError("private"), stage="harness_native") is None
    with local.verified_request_scope(tenant_id="default", subject="human:alice", scope_id="a" * 64):
        monkeypatch.delenv("RUNTIME_BUILDER_LOCAL_DIAGNOSTICS")
        async with diag.owned_run_scope("run_synthetic", subject="human:alice", tenant_id="default"):
            assert diag.capture_current(ValueError("private"), stage="execution_model_verify") is None


@pytest.mark.parametrize("failure", ["authorization", "native", "cancel"])
def test_actual_harness_stage_and_cancellation_without_model(environment, configured, monkeypatch, failure):
    from fastapi import HTTPException

    from ai_contract import HookSet, SessionSpec, TurnInput
    from runtime.execution import builder_managed_bridge as bridge
    from runtime.execution import builder_managed_definition as definition
    from runtime.harness.builder_managed import ManagedBuilderHarness

    packet = admitted(environment, monkeypatch)
    rid = packet["run_id"]
    tenant = environment[2]
    calls = []

    async def authorize(*args, **kwargs):
        if failure == "authorization":
            raise HTTPException(403, "private denied source")

    async def choose(body):
        calls.append(1)
        if failure == "cancel":
            raise asyncio.CancelledError()
        raise ValueError("private native-side protocol error")

    monkeypatch.setattr(bridge, "authorize_binding", authorize)

    async def exercise():
        async with db.SessionLocal() as session:
            row = await session.get(db.Run, rid)
            row.state = "working"
            agent = await session.scalar(
                select(db.AgentVersion).where(
                    db.AgentVersion.agent_id == row.agent_id,
                    db.AgentVersion.version == row.agent_version,
                    db.AgentVersion.tenant_id == tenant,
                )
            )
            messages = (await session.get(db.RunInput, rid)).messages
            await session.commit()
        adapter = ManagedBuilderHarness(decide=choose)
        events = []
        with local.verified_request_scope(tenant_id=tenant, subject="human:alice", scope_id="a" * 64):

            async def consume():
                async with diag.owned_run_scope(rid, subject="human:alice", tenant_id=tenant):
                    handle = await adapter.open_session(
                        SessionSpec(
                            run_id=rid,
                            agent_id=agent.agent_id,
                            agent_version=agent.version,
                            model_alias=agent.model_alias,
                            system_prompt=agent.system_prompt,
                            subject="human:alice",
                            tenant_id=tenant,
                        )
                    )
                    adapter.bind_credential(handle, "synthetic-user")
                    try:
                        events.extend(
                            [
                                e
                                async for e in adapter.run_turn(
                                    handle, TurnInput(messages=messages), definition.tool_specs(agent.version), [], HookSet()
                                )
                            ]
                        )
                    finally:
                        await adapter.interrupt(handle, rid)

            if failure == "authorization":
                with pytest.raises(HTTPException):
                    await consume()
            else:
                await consume()
        return events

    events = environment[0].portal.call(exercise)
    records = [json.loads(p.read_text()) for p in configured.glob("builder-failure-*.json")]
    assert len(calls) == (0 if failure == "authorization" else 1)
    assert len(records) == (0 if failure == "cancel" else 1)
    if records:
        assert records[0]["failure_stage"] == ("harness_authorization" if failure == "authorization" else "harness_native")
    if failure == "cancel":
        assert any(getattr(e, "stop_reason", None) == "cancelled" for e in events)


def test_actual_open_session_spec_mismatch_preserves_error_and_records_owned_stage(environment, configured, monkeypatch):
    from ai_contract import SessionSpec
    from runtime.execution import builder_managed_definition as definition
    from runtime.harness.builder_managed import ManagedBuilderHarness

    packet = admitted(environment, monkeypatch)
    rid = packet["run_id"]
    tenant = environment[2]

    async def exercise():
        adapter = ManagedBuilderHarness()
        with local.verified_request_scope(tenant_id=tenant, subject="human:alice", scope_id="a" * 64):
            async with diag.owned_run_scope(rid, subject="human:alice", tenant_id=tenant):
                with pytest.raises(ValueError):
                    await adapter.open_session(
                        SessionSpec(
                            run_id=rid,
                            agent_id=definition.derive_id(tenant),
                            agent_version=definition.VERSION,
                            model_alias=definition.MODEL_ALIAS,
                            system_prompt="intentional synthetic spec mismatch",
                            subject="human:alice",
                            tenant_id=tenant,
                        )
                    )
        assert not adapter._sessions

    environment[0].portal.call(exercise)
    records = [json.loads(p.read_text()) for p in configured.glob("builder-failure-*.json")]
    assert len(records) == 1 and records[0]["run_id"] == rid and records[0]["failure_stage"] == "harness_open_binding"
    assert records[0]["error_kind"] == "contract_error"


def test_signed_original_runner_catches_authorization_http_exception_with_single_diagnostic(environment, configured, monkeypatch):
    from fastapi import HTTPException

    from runtime.execution import builder_managed_bridge as bridge
    from runtime.execution import builder_managed_definition as definition
    from runtime.execution import builder_model14
    from runtime.harness import registry
    from runtime.harness.builder_managed import ManagedBuilderHarness

    packet = start_body(environment)
    rid = packet["run_id"]
    verified = []
    decisions = []

    def stub_verified_assets():
        verified.append(1)
        return builder_model14.manifest()  # Explicit test-only asset-proof standin, no full hash/no model.

    async def deny(*args, **kwargs):
        raise HTTPException(403, "private current authorization denied")

    async def no_native(body):
        decisions.append(1)
        pytest.fail("Authorization refusal must precede decider")

    monkeypatch.setattr(builder_model14, "verify", stub_verified_assets)
    monkeypatch.setattr(bridge, "authorize_binding", deny)
    monkeypatch.setitem(registry._REGISTRY, definition.HARNESS, ManagedBuilderHarness(decide=no_native))
    monkeypatch.setattr(api.runner, "drive", ORIGINAL_DRIVE)
    response = environment[0].post("/v1/builder/managed-runs", json=packet, headers=signed(packet, environment))
    assert response.status_code == 200 and response.json()["state"] == "failed", response.text
    assert verified == [1] and decisions == [] and not environment[-1]
    records = [json.loads(p.read_text()) for p in configured.glob("builder-failure-*.json")]
    assert len(records) == 1 and records[0]["run_id"] == rid
    assert records[0]["failure_stage"] == "harness_authorization" and records[0]["error_kind"] == "authorization_rejected"
    assert records[0]["native_output_availability"] == "not_requested_at_stage"

    async def actual_events():
        async with db.SessionLocal() as session:
            rows = (await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == rid))).all()
            assert sum(e.type == "model.request" for e in rows) == 1  # Runner records intent before Harness current auth.
            assert not any(e.type in {"model.response", "tool.requested"} for e in rows)

    environment[0].portal.call(actual_events)
