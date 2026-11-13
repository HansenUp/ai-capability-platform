"""Explicit none vs inherited defaults; actual bounded/reuse and assembler link."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from test_r2_quality_reuse import OWNER, seed

from runtime.assemble import assembler
from runtime.quality import regression, reuse
from runtime.quality import tool_configuration as tools
from runtime.state import db


def agent(config):
    return SimpleNamespace(config=config, model_alias="mock", harness="mock", retrieval_config=None)


@pytest.mark.parametrize("config,mode,names", [({}, "inherit_default", ("echo",)),
    ({"tools": []}, "none", ()), ({"tools": ["ticket.search"]}, "selected", ("ticket.search",))])
def test_declared_semantics_equal_unchanged_assembler_default(config, mode, names):
    before = deepcopy(config)
    result = tools.resolve(config)
    assert (result.mode, result.names) == (mode, names)
    assert result.names == tuple(config.get("tools", ["echo"])) and config == before
    if mode == "none":
        regression.bounded(agent(config))
    else:
        with pytest.raises(tools.ToolConfigurationError) as error:
            regression.bounded(agent(config))
        assert error.value.status_code == 409


@pytest.mark.parametrize("value", [None, False, "echo", {}, [None], [""], ["echo", "echo"]])
def test_malformed_declared_tools_fail_closed_not_silently_none(value):
    with pytest.raises(tools.ToolConfigurationError) as error:
        regression.bounded(agent({"tools": value}))
    assert error.value.code == "QUALITY_TOOLS_INVALID"


def test_existing_readonly_tool_profile_still_uses_original_strict_guard(monkeypatch):
    called = []
    monkeypatch.setattr(regression.tool_evidence, "bounded", lambda a: called.append(a.config) or True)
    regression.bounded(agent({"tools": ["ticket.search"], "quality_tools": {"policy": "local-readonly-tools-v1"}}))
    assert len(called) == 1
    with pytest.raises(HTTPException):
        regression.bounded(agent({"tools": [], "user_input": True}))


def test_real_assembler_business_declaration_matches_none_and_default(monkeypatch):
    async def unavailable(*args, **kwargs):
        import httpx
        raise httpx.ConnectError("synthetic catalog unavailable")
    monkeypatch.setattr(assembler.gateway_client, "request", unavailable)

    async def run():
        for config in [{}, {"tools": []}]:
            selected = tools.resolve(config)
            actual = await assembler.discover_core_tools("human:synthetic", "synthetic", list(selected.names))
            assert [x.name for x in actual] == list(selected.names)
    asyncio.run(run())


@pytest.mark.parametrize("config,code,action", [
    ({}, "QUALITY_TOOLS_INHERITED_DEFAULT", "select_no_tools_and_save_new_candidate"),
    ({"tools": ["ticket.search"]}, "QUALITY_TOOLS_SELECTED_UNSUPPORTED", "configure_supported_tool_quality_or_select_no_tools"),
    ({"tools": None}, "QUALITY_TOOLS_INVALID", "correct_tool_selection_and_save_new_candidate"),
])
def test_owned_frozen_reuse_returns_fixed_actionable_code_without_mutation(client, config, code, action):
    async def run():
        identifier = await seed()
        async with db.SessionLocal() as session:
            dataset = await session.get(reuse.datasets.QualityDataset, identifier)
            from sqlalchemy import select
            target = await session.scalar(select(db.AgentVersion).where(
                db.AgentVersion.agent_id == dataset.agent_id, db.AgentVersion.version == "2"))
            target.config = deepcopy(config)
            await session.commit()
            before = deepcopy(dataset.frozen_cases), dataset.dataset_digest, dataset.revision
            result = await reuse.inspect(session, identifier, "2", OWNER)
            assert result["status"] == "unavailable" and result["compatible"] is False
            assert result["reason_codes"] == [code] and result["next_action"] == "resolve_unavailable"
            assert tools.next_action(code) == action  # Internal help mapping; not an expanded public enum.
            await session.refresh(dataset)
            assert (dataset.frozen_cases, dataset.dataset_digest, dataset.revision) == before
    asyncio.run(run())
