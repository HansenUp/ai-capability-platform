"""Quality evidence cannot silently follow execution changes or rollout bookkeeping."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from runtime.api.auth import Principal
from runtime.quality import common
from runtime.state.db import AgentVersion, RunEventRow, SessionLocal


async def test_execution_digest_ignores_rollout_but_tracks_content(client):
    async with SessionLocal() as session:
        agent = await session.scalar(select(AgentVersion).where(AgentVersion.agent_id == "demo"))
        initial = common.source_binding(agent)
        agent.rollout_percent = 0
        agent.rollout_allowlist = ["human:reviewer"]
        agent.eval_run_ref = "quality:example"
        agent.revision += 1
        assert common.config_digest(agent) == initial["config_digest"]
        assert common.snapshot_digest(agent) == initial["snapshot_digest"]
        agent.model_resolved = "different-execution-version"
        assert common.snapshot_digest(agent) != initial["snapshot_digest"]
        agent.system_prompt += "changed"
        assert common.config_digest(agent) != initial["config_digest"]
        await session.rollback()


def test_quality_requires_verified_nondelegated_human():
    for principal in (
        Principal("human:alice"),
        Principal("app:service", auth_method="client_credentials", token="not-a-user"),  # noqa: S106 - intentionally invalid test principal
        Principal("human:alice", auth_method="user", token="verified", actor="agent:delegate", client_id="web"),  # noqa: S106 - intentionally delegated test principal
    ):
        with pytest.raises(HTTPException) as exc:
            common.human(principal)
        assert exc.value.status_code == 403


async def test_new_run_records_server_execution_provenance(client):
    response = client.post("/v1/messages", json={"agent_id": "demo", "messages": [{"role": "user", "content": "hello"}], "stream": False})
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]
    async with SessionLocal() as session:
        event = await session.scalar(select(RunEventRow).where(RunEventRow.run_id == run_id, RunEventRow.seq == 1))
        agent = await session.scalar(select(AgentVersion).where(AgentVersion.agent_id == "demo"))
        assert event.payload["quality_source"] == common.source_binding(agent)
