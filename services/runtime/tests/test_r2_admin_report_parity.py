"""管理摘要必须与 owner 报告同源同结果：服务端复核复用 Run 冻结的工具证据。

产品缺陷（P0 E2E parent-e2e-e）：owner 报告 1/1 publish_eligible，管理摘要（发布闸门
实际读取）verified 0/1 blocked，因为服务端无终端用户令牌时重推目录绑定失败。
"""

from __future__ import annotations

import asyncio
import dataclasses
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
import runtime_policy_stub
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer
from test_r2_isolated_quality_chain import freeze, replay

from runtime import gateway_client
from runtime.api import auth
from runtime.guard import gate
from runtime.quality import tool_evidence as tools
from runtime.state import db


class GatewayCatalog:
    """产品形状的能力网关：权威目录在服务态要求终端用户令牌（缺失即 401）。"""

    def __init__(self) -> None:
        self.description = "网关权威目录：按工单号查询工单详情"
        self.require_user_token = True

    def tool(self) -> dict:
        return tools.LOCAL_TOOLS["ticket.get"].model_dump(mode="json") | {"description": self.description}

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            token = request.headers.get("X-AI-User-Token") or request.headers.get("Authorization", "")
            if self.require_user_token and not token:
                return httpx.Response(401, json={"detail": "user token required"})
            if request.url.path == "/authz/check":
                # Same product-shaped gateway also answers the PDP check used by
                # the fresh selected admission before a Run is dispatched.
                return httpx.Response(200, json={"decision": "allow", "reason": None})
            assert request.url.path == "/capabilities"
            # The real directory echoes the subject/agent binding it was asked
            # for; selected admission validates that binding strictly.
            params = request.url.params
            return httpx.Response(
                200,
                json={
                    "subject": params.get("subject"),
                    "agent": params.get("agent"),
                    "tools": [self.tool() | {"system": "ticket", "tenant": "default"}],
                },
            )

        return httpx.MockTransport(handler)


@pytest.fixture
def chain(client, monkeypatch):
    provider, agent_id = IdP(), "admin-parity-" + uuid4().hex[:12]
    monkeypatch.setenv("RUNTIME_SYNTHETIC_TOOL_QUALITY", "1")
    monkeypatch.setenv("QUALITY_MIN_ITEMS", "1")
    monkeypatch.setenv("QUALITY_MIN_PASS_RATE", "1")
    monkeypatch.setattr(tools, "settings", dataclasses.replace(tools.settings, runtime_env="dev", tool_dispatch="local"))
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings, auth_required=True, runtime_env="dev", jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE
        ),
    )
    for name in tools.ALLOWED:
        monkeypatch.setitem(tools.LOCAL_TOOLS, name, tools.LOCAL_TOOLS[name].model_copy(update={"data_class": "public"}))
    from runtime.loop import toolbroker

    monkeypatch.setattr(toolbroker, "settings", replace(toolbroker.settings, tool_result_offload_tokens=8000))
    monkeypatch.setattr(gate, "_policy_transport", runtime_policy_stub.transport())
    auth.set_transport_for_tests(provider.transport())
    tenant = "default"
    owner = bearer(provider.token({"sub": "alice", "tenant": tenant}))
    admin = bearer(provider.token({"sub": "platform-admin", "tenant": tenant, "realm_access": {"roles": ["platform-admin"]}}))

    async def seed():
        async with db.SessionLocal() as session:
            agent = db.AgentVersion(
                agent_id=agent_id,
                version="1",
                tenant_id=tenant,
                model_alias="mock",
                harness="mock",
                system_prompt="",
                config={"tools": ["ticket.get"], "quality_tools": {"policy": tools.POLICY}, "data_class": "public"},
                status="published",
            )
            session.add(agent)
            await session.commit()
            return agent

    agent = asyncio.run(seed())
    catalog = GatewayCatalog()
    gateway_client.set_transport_for_tests(catalog.transport())
    yield client, owner, admin, tenant, agent, catalog
    gateway_client.set_transport_for_tests(None)
    auth.set_transport_for_tests(None)


def actual_chain(client, owner, agent):
    """真实工具 Run → 固化 → 冻结 → 新子 Run 回归；来源 Run 与子 Run 不同。"""
    source = client.post(
        "/v1/messages",
        headers=owner,
        json={
            "agent_id": agent.agent_id,
            "agent_version": "1",
            "stream": False,
            "messages": [{"role": "user", "content": '!tool ticket.get {"id":"SYNTHETIC-1"}'}],
        },
    )
    assert source.status_code == 200, source.text
    preview, dataset = freeze(client, owner, source.json()["run_id"], agent.agent_id)
    assert preview["tool_evidence"]["call_count"] == 1, preview
    # 来源 Run 的冻结绑定由网关权威目录产生，与本地注册表 spec 不同（正是 P0 的触发条件）。
    assert preview["tool_evidence"]["binding"]["tools"][0]["spec_digest"] != tools.current_binding(agent)["tools"][0]["spec_digest"]
    actual, report = replay(client, owner, agent.agent_id, "1", dataset)
    assert actual["children"][0]["run_id"] != source.json()["run_id"]
    return actual, report


def summary(client, admin, tenant, regression_id):
    response = client.get("/admin/quality/reports/" + regression_id, headers=admin, params={"tenant_id": tenant})
    assert response.status_code == 200, response.text
    return response.json()


def test_admin_management_summary_equals_owner_report(chain):
    client, owner, admin, tenant, agent, _ = chain
    actual, report = actual_chain(client, owner, agent)
    assert report["publish_eligible"] is True and report["reasons"] == [], report
    value = summary(client, admin, tenant, actual["regression_id"])
    assert value["selected_count"] == value["verified_count"] == value["passed_count"] == 1, value
    assert value["publish_eligible"] is True and value["gate_status"] == "passed" and value["reasons"] == [], value


def test_admin_rejects_tampered_child_tool_result(chain):
    client, owner, admin, tenant, agent, _ = chain
    actual, _ = actual_chain(client, owner, agent)
    child_run = actual["children"][0]["run_id"]

    async def tamper():
        async with db.SessionLocal() as session:
            row = (
                await session.scalars(
                    select(db.RunEventRow).where(db.RunEventRow.run_id == child_run, db.RunEventRow.type == "tool.result")
                )
            ).one()
            row.payload = {**row.payload, "output": {"id": "SYNTHETIC-1", "status": "tampered"}}
            await session.commit()

    client.portal.call(tamper)
    value = summary(client, admin, tenant, actual["regression_id"])
    assert value["verified_count"] == 0 and value["passed_count"] == 0, value
    assert value["publish_eligible"] is False and "SOURCE_CASES_NOT_ALL_PASSED" in value["reasons"], value


def test_admin_rejects_missing_child_tool_evidence(chain):
    client, owner, admin, tenant, agent, _ = chain
    actual, _ = actual_chain(client, owner, agent)
    child_run = actual["children"][0]["run_id"]

    async def drop():
        async with db.SessionLocal() as session:
            row = (
                await session.scalars(
                    select(db.RunEventRow).where(db.RunEventRow.run_id == child_run, db.RunEventRow.type == "tool.result")
                )
            ).one()
            await session.delete(row)
            await session.commit()

    client.portal.call(drop)
    value = summary(client, admin, tenant, actual["regression_id"])
    assert value["verified_count"] == 0, value
    assert value["publish_eligible"] is False and "SOURCE_CASES_NOT_ALL_PASSED" in value["reasons"], value


def test_admin_rejects_unverifiable_source_run(chain):
    client, owner, admin, tenant, agent, _ = chain
    actual, _ = actual_chain(client, owner, agent)
    child_run = actual["children"][0]["run_id"]

    async def fail():
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, child_run, populate_existing=True)
            run.state = "failed"
            await session.commit()

    client.portal.call(fail)
    value = summary(client, admin, tenant, actual["regression_id"])
    assert value["verified_count"] == 0, value
    assert value["publish_eligible"] is False, value
    assert "SOURCE_CASES_NOT_ALL_PASSED" in value["reasons"], value


def test_admin_rejects_catalog_drift_when_directory_reachable(chain):
    client, owner, admin, tenant, agent, catalog = chain
    actual, _ = actual_chain(client, owner, agent)
    catalog.require_user_token = False  # 目录在服务端可达时仍必须逐字段复现冻结绑定
    catalog.description = "目录已漂移：说明被修改"
    value = summary(client, admin, tenant, actual["regression_id"])
    assert value["verified_count"] == 0, value
    assert value["publish_eligible"] is False and "SOURCE_CASES_NOT_ALL_PASSED" in value["reasons"], value
