"""Run 冻结的 quality_tools 绑定是权威来源；当前目录必须能复现它（可达则权威目录，不可达则本地回退）。"""

from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi import HTTPException
from test_r2_tool_quality_evidence import events as base_events
from test_r2_tool_quality_evidence import setup as tool_setup

from ai_contract import ToolSpec
from runtime import gateway_client
from runtime.quality import tool_evidence as tools
from runtime.state import db

_ = tool_setup  # 复用真实签名授权 + 策略桩夹具（pytest 按导入名注册）


class Catalog:
    """可控的网关 /capabilities 目录：description 变化即 spec 漂移（schema 保持不变）。"""

    def __init__(self, description: str = "网关权威目录：按工单号查询工单详情") -> None:
        self.description = description
        self.reachable = True

    def tool(self) -> dict:
        return tools.LOCAL_TOOLS["ticket.get"].model_dump(mode="json") | {"description": self.description}

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            if not self.reachable:
                raise httpx.ConnectError("synthetic gateway unreachable", request=request)
            assert request.url.path == "/capabilities"
            return httpx.Response(200, json={"tools": [self.tool() | {"system": "ticket", "tenant": "default"}]})

        return httpx.MockTransport(handler)

    def binding(self, agent):
        return tools.spec_binding(agent, [ToolSpec(**self.tool())])


def run_events(agent, binding):
    rows = base_events(agent)
    rows[0].payload["quality_tools"] = binding
    return rows


def capture(agent, principal, rows):
    async def go():
        async with db.SessionLocal() as session:
            return await tools.validate_run(session, agent, principal, rows)

    return asyncio.run(go())


@pytest.fixture
def catalog(tool_setup):
    agent, principal, _ = tool_setup
    value = Catalog()
    gateway_client.set_transport_for_tests(value.transport())
    yield agent, principal, value
    gateway_client.set_transport_for_tests(None)


def test_reachable_gateway_binding_is_authoritative_and_captured(catalog):
    agent, principal, cat = catalog
    frozen = cat.binding(agent)
    assert frozen != tools.current_binding(agent)  # 网关权威 spec 与本地注册表不同（schema 相同）
    evidence = capture(agent, principal, run_events(agent, frozen))
    assert evidence["binding"] == frozen
    assert evidence["call_count"] == 1


def test_reachable_gateway_catalog_drift_is_rejected(catalog):
    agent, principal, cat = catalog
    rows = run_events(agent, cat.binding(agent))
    cat.description = "目录已漂移：说明被修改"  # 同一工具的新规范，digest 不再相等
    with pytest.raises(HTTPException) as error:
        capture(agent, principal, rows)
    assert error.value.status_code == 409


def test_reachable_gateway_rejects_local_registry_binding(catalog):
    """网关可达时不得用 LOCAL_TOOLS 重算结果冒充执行绑定（原缺陷路径）。"""
    agent, principal, _ = catalog
    with pytest.raises(HTTPException) as error:
        capture(agent, principal, base_events(agent))
    assert error.value.status_code == 409


def test_unreachable_gateway_keeps_local_registry_fallback(catalog):
    agent, principal, cat = catalog
    cat.reachable = False
    evidence = capture(agent, principal, base_events(agent))
    assert evidence["binding"] == tools.current_binding(agent)


def test_unreachable_gateway_does_not_accept_other_catalog_binding(catalog):
    agent, principal, cat = catalog
    rows = run_events(agent, cat.binding(agent))
    cat.reachable = False
    with pytest.raises(HTTPException) as error:
        capture(agent, principal, rows)
    assert error.value.status_code == 409


def test_frozen_binding_shape_is_validated(catalog):
    agent, principal, cat = catalog
    frozen = cat.binding(agent)
    for broken in (
        {"schema": "other", "policy_digest": frozen["policy_digest"], "tools": frozen["tools"]},
        {**frozen, "policy_digest": "0" * 64},
        {**frozen, "extra": True},
        {**frozen, "tools": frozen["tools"] + [frozen["tools"][0]]},
    ):
        with pytest.raises(HTTPException) as error:
            capture(agent, principal, run_events(agent, broken))
        assert error.value.status_code == 409
