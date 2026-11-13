"""Transactional Agent admission, shared by inline and durable Run creation.

A slot is a nonterminal Run, not a process or lease. Waiting for input/approval
retains admission; lost workers can recover the same Run without acquiring twice.
Terminal state commits release capacity automatically through the Run projection.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ai_contract import RunState
from ai_contract.execution_limits import ExecutionLimitsConfigError as ExecutionLimitsConfigError
from ai_contract.execution_limits import config_of as config_of
from runtime.state.db import AgentConcurrencyGuard, AgentVersion, Run, RunConcurrencyPolicy


class ConcurrencyLimitExceeded(RuntimeError):
    """No Run was created; callers may retry after an existing Run terminates."""

    def __init__(self, limit: int, active: int) -> None:
        self.detail = {"code": "agent_concurrency_limit", "limit": limit, "active": active}
        super().__init__(f"Agent concurrency limit {limit} reached ({active} active Runs)")


async def admit_run(session: AsyncSession, agent: AgentVersion, run_id: str) -> None:
    """Reserve in the caller's Run creation transaction; caller owns commit.

    Lock order is always guard then Run/policy. Locking selects guarantee current
    reads on MySQL REPEATABLE READ. SQLite's guard write serializes admissions.
    All requests acquire the guard, including unconfigured versions, so an old
    unlimited version cannot race past another active version's frozen limit.
    """
    requested = config_of(agent.config)
    values = {"tenant_id": agent.tenant_id, "agent_id": agent.agent_id, "revision": 0}
    dialect = session.get_bind().dialect.name
    statement: Any
    if dialect == "sqlite":
        statement = sqlite_insert(AgentConcurrencyGuard).values(**values).on_conflict_do_nothing()
    elif dialect == "mysql":
        statement = mysql_insert(AgentConcurrencyGuard).values(**values)
        statement = statement.on_duplicate_key_update(revision=AgentConcurrencyGuard.revision)
    else:
        raise RuntimeError(f"Agent concurrency admission does not support database dialect {dialect}")
    await session.execute(statement)
    await session.execute(
        update(AgentConcurrencyGuard)
        .where(AgentConcurrencyGuard.tenant_id == agent.tenant_id, AgentConcurrencyGuard.agent_id == agent.agent_id)
        .values(revision=AgentConcurrencyGuard.revision + 1)
    )
    # Query the actual state, never an independently maintained counter. An
    # expired lease is still admitted; only a terminal state frees its slot.
    active_rows = (
        await session.execute(
            select(Run.run_id, RunConcurrencyPolicy.max_concurrent_runs)
            .outerjoin(RunConcurrencyPolicy, RunConcurrencyPolicy.run_id == Run.run_id)
            .where(
                Run.tenant_id == agent.tenant_id,
                Run.agent_id == agent.agent_id,
                Run.state.not_in(tuple(state.value for state in RunState if state.terminal)),
            )
            .with_for_update()
        )
    ).all()
    # Idempotent re-entry for an already persisted Run, never another slot.
    if any(row[0] == run_id for row in active_rows):
        return
    limits = [int(row[1]) for row in active_rows if row[1] is not None]
    if requested is not None:
        limits.append(requested)
    if limits and len(active_rows) >= min(limits):
        raise ConcurrencyLimitExceeded(min(limits), len(active_rows))
    if requested is not None:
        session.add(RunConcurrencyPolicy(run_id=run_id, max_concurrent_runs=requested))
        await session.flush()
