"""Actual admin HTTP/ORM and quality refusal retain the saved tool declaration."""
import asyncio
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from test_r2_quality_reuse import OWNER, seed

from runtime.quality import reuse
from runtime.state import db


@pytest.mark.parametrize("config", [{"tools": []}, {}, {"tools": ["echo"]}])
def test_admin_snapshot_preserves_declared_tools_exactly(client, config):
    identifier = "tool-wire-"+uuid4().hex[:12]
    body = {"agent_id": identifier, "version": "1", "tenant_id": "default", "model_alias": "mock",
            "harness": "mock", "system_prompt": "Public text", "config": config}
    response = client.post("/admin/agents", json=body)
    assert response.status_code == 201, response.text

    async def read():
        async with db.SessionLocal() as session:
            row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == identifier))
            assert row.config == config
    asyncio.run(read())


def test_quality_403_is_not_converted_to_tool_reason_or_unavailable(client, monkeypatch):
    async def run():
        identifier = await seed()

        def denied(unused):
            raise HTTPException(403, "fixed current authorization denial")

        monkeypatch.setattr(reuse.regression, "bounded", denied)
        async with db.SessionLocal() as session:
            with pytest.raises(HTTPException) as error:
                await reuse.inspect(session, identifier, "2", OWNER)
            assert error.value.status_code == 403
    asyncio.run(run())
