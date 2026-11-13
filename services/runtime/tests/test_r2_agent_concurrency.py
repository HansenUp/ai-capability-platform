"""Real database contention and state-dependent admission, no process semaphore."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from ai_contract import RunState
from runtime.execution.concurrency import ConcurrencyLimitExceeded, ExecutionLimitsConfigError, admit_run, config_of
from runtime.state.db import AgentVersion, Base, Run, RunConcurrencyPolicy
from runtime.state.eventlog import EventLog


def agent(limit=2, *, tenant="concurrency-test", aid="agent", version="1"):
    return AgentVersion(
        tenant_id=tenant,
        agent_id=aid,
        version=version,
        model_alias="mock",
        harness="mock",
        system_prompt="synthetic",
        config={} if limit is None else {"execution_limits": {"max_concurrent_runs": limit}},
    )


@pytest.fixture
async def sessions(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/admission.db", connect_args={"timeout": 10})
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def submit(sessions, av, rid, *, state="submitted", rollback=False):
    async with sessions() as session:
        await admit_run(session, av, rid)
        session.add(
            Run(
                run_id=rid,
                tenant_id=av.tenant_id,
                agent_id=av.agent_id,
                agent_version=av.version,
                model_alias="mock",
                subject="synthetic",
                state=state,
            )
        )
        if rollback:
            await session.flush()
            await session.rollback()
        else:
            await session.commit()
    return rid


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        1,
        {"other": 1},
        {"max_concurrent_runs": True},
        {"max_concurrent_runs": "2"},
        {"max_concurrent_runs": 1.5},
        {"max_concurrent_runs": 0},
        {"max_concurrent_runs": 1001},
        {"max_concurrent_runs": None},
    ],
)
def test_strict_configuration(value):
    with pytest.raises(ExecutionLimitsConfigError):
        config_of({"execution_limits": value})


def test_legacy_and_boundaries():
    assert config_of({}) is None
    assert config_of({"execution_limits": {}}) is None
    assert config_of({"execution_limits": {"max_concurrent_runs": 1}}) == 1
    assert config_of({"execution_limits": {"max_concurrent_runs": 1000}}) == 1000


async def test_independent_connections_contend_without_oversubscription(sessions):
    start = asyncio.Event()

    async def contender(index):
        await start.wait()
        try:
            return await submit(sessions, agent(3), f"run-race-{index}")
        except ConcurrencyLimitExceeded as error:
            assert error.detail == {"code": "agent_concurrency_limit", "limit": 3, "active": 3}
            return None

    tasks = [asyncio.create_task(contender(index)) for index in range(16)]
    start.set()
    result = await asyncio.gather(*tasks)
    assert len([item for item in result if item]) == 3
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Run)) == 3
        assert await session.scalar(select(func.count()).select_from(RunConcurrencyPolicy)) == 3


@pytest.mark.parametrize("state", ["submitted", "working", "input-required", "auth-required"])
async def test_nonterminal_and_expired_worker_retain_slot(sessions, state):
    await submit(sessions, agent(1), "run-waiting", state=state)
    async with sessions() as session:
        await session.execute(
            update(Run)
            .where(Run.run_id == "run-waiting")
            .values(lease_owner="dead-worker", lease_epoch=7, lease_expires_at=datetime.now(UTC) - timedelta(days=1))
        )
        await session.commit()
    with pytest.raises(ConcurrencyLimitExceeded):
        await submit(sessions, agent(1), "run-extra")
    # Recovery/resume of the existing Run is idempotent, and does not duplicate
    # policy or reserve a second slot when the worker lease changes.
    async with sessions() as session:
        await admit_run(session, agent(1), "run-waiting")
        await session.execute(update(Run).where(Run.run_id == "run-waiting").values(lease_owner="new-worker", lease_epoch=8))
        await session.commit()
        assert await session.scalar(select(func.count()).select_from(RunConcurrencyPolicy)) == 1


@pytest.mark.parametrize("terminal", ["completed", "failed", "canceled"])
async def test_terminal_commit_releases_and_rollback_does_not(sessions, terminal):
    await submit(sessions, agent(1), "run-first")
    async with sessions() as session:
        await EventLog(session).transition("run-first", RunState.WORKING)
        await EventLog(session).transition("run-first", RunState(terminal))
        await session.rollback()
    with pytest.raises(ConcurrencyLimitExceeded):
        await submit(sessions, agent(1), "run-denied")
    async with sessions() as session:
        await EventLog(session).transition("run-first", RunState.WORKING)
        await EventLog(session).transition("run-first", RunState(terminal))
        await session.commit()
    await submit(sessions, agent(1), "run-next")


async def test_versions_unlimited_and_existing_legacy_runs_share_scope(sessions):
    await submit(sessions, agent(None, version="legacy"), "run-old")
    with pytest.raises(ConcurrencyLimitExceeded) as caught:
        await submit(sessions, agent(1, version="strict"), "run-strict")
    assert caught.value.detail["active"] == 1
    await submit(sessions, agent(2, version="strict"), "run-strict-two")
    # Neither an unlimited version nor a looser new version bypasses the active
    # immutable policy. Rejected policy rows are transactionally rolled back.
    for candidate in (agent(None, version="unlimited"), agent(1000, version="loose")):
        with pytest.raises(ConcurrencyLimitExceeded) as caught:
            await submit(sessions, candidate, "run-bypass")
        assert caught.value.detail["limit"] == 2


async def test_tenant_and_agent_isolation_and_rollback(sessions):
    await submit(sessions, agent(1), "run-one")
    await submit(sessions, agent(1, tenant="other-tenant"), "run-other-tenant")
    await submit(sessions, agent(1, aid="other-agent"), "run-other-agent")
    await submit(sessions, agent(1, aid="rolled-back"), "run-rolled-back", rollback=True)
    await submit(sessions, agent(1, aid="rolled-back"), "run-committed")
    async with sessions() as session:
        assert await session.get(RunConcurrencyPolicy, "run-rolled-back") is None
        assert await session.scalar(select(func.count()).select_from(Run)) == 4


def test_actual_async_and_inline_api_conflict_without_partial_run(client, monkeypatch):
    from runtime.api import messages
    from runtime.state.db import SessionLocal

    async def hold_queue(*args, **kwargs):
        return None

    monkeypatch.setattr(messages, "_requeue", hold_queue)
    aid = "concurrency-api-" + uuid.uuid4().hex[:12]
    created = client.post(
        "/admin/agents",
        json={
            "agent_id": aid,
            "version": "1",
            "harness": "mock",
            "system_prompt": "synthetic",
            "config": {"execution_limits": {"max_concurrent_runs": 1}},
        },
    )
    assert created.status_code == 201, created.text
    published = client.post(f"/admin/agents/{aid}/versions/1/publish", json={"eval_passed": True})
    assert published.status_code == 200, published.text
    body = {"agent_id": aid, "input": [{"role": "user", "content": "synthetic"}]}
    first = client.post("/v1/runs", json=body)
    assert first.status_code == 202, first.text
    rid = first.json()["run_id"]
    try:
        for path, payload in (("/v1/runs", body), ("/v1/messages", {"agent_id": aid, "messages": body["input"]})):
            denied = client.post(path, json=payload)
            assert denied.status_code == 409, denied.text
            assert denied.json()["code"] == "AGENT_CONCURRENCY_LIMIT"
            assert denied.json()["constraint"] == {"code": "agent_concurrency_limit", "limit": 1, "active": 1}

        async def count_runs():
            async with SessionLocal() as session:
                return await session.scalar(select(func.count()).select_from(Run).where(Run.agent_id == aid))

        assert client.portal.call(count_runs) == 1
        canceled = client.post(f"/v1/runs/{rid}/cancel")
        assert canceled.status_code == 200, canceled.text
        next_run = client.post("/v1/runs", json=body)
        assert next_run.status_code == 202, next_run.text
        assert client.post(f"/v1/runs/{next_run.json()['run_id']}/cancel").status_code == 200
    finally:
        client.post(f"/v1/runs/{rid}/cancel")
