"""兼容预检（reuse.inspect）与 Run 冻结绑定同源：网关可达按权威目录复验，不可达回退本地注册表（D2）。"""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from test_r2_quality_binding_authority import Catalog
from test_r2_tool_quality_evidence import setup as tool_setup

from runtime import gateway_client
from runtime.quality import datasets, reuse, tool_evidence
from runtime.state import db

_ = tool_setup  # 复用真实签名授权 + 工具质量策略桩夹具


@pytest.fixture
def catalog(tool_setup):
    agent, principal, _ = tool_setup
    value = Catalog()
    gateway_client.set_transport_for_tests(value.transport())
    yield agent, principal, value
    gateway_client.set_transport_for_tests(None)


def case_of(binding):
    return {
        "case_id": "case",
        "input": "hello",
        "expected_output": "baseline",
        "tool_evidence": {"binding": binding},
    }


async def seed(agent, principal, case):
    """冻结数据集只保留 compare 需要的绑定；来源 capture 复核由其它用例覆盖（此处隔离比较逻辑）。"""
    identifier = str(uuid4())
    async with db.SessionLocal() as session:
        row = datasets.QualityDataset(
            dataset_id=identifier,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            agent_id=agent.agent_id,
            name="tool-baseline",
            state="frozen",
            revision=2,
            capture_ids=[],
            frozen_cases=[case],
        )
        row.dataset_digest = datasets.frozen_digest(row, [case])
        session.add(row)
        await session.commit()
    return identifier


async def preflight(agent, principal, case):
    identifier = await seed(agent, principal, case)
    async with db.SessionLocal() as session:
        return await reuse.inspect(session, identifier, agent.version, principal)


@pytest.fixture
def no_source_recheck(monkeypatch):
    """来源 capture 复核与本用例目标（绑定同源比较）无关，已由 isolated-quality 链覆盖。"""

    async def skip(*args, **kwargs):
        return None

    monkeypatch.setattr(reuse.source_contracts, "recheck_case", skip)


def test_reachable_gateway_fresh_binding_passes_preflight(catalog, no_source_recheck):
    agent, principal, cat = catalog
    frozen = cat.binding(agent)
    assert frozen != tool_evidence.current_binding(agent)  # 网关权威 spec 与本地注册表不同源
    result = asyncio.run(preflight(agent, principal, case_of(frozen)))
    assert result["status"] == "ready" and result["compatible"] is True
    assert result["reason_codes"] == [] and result["next_action"] == "run_regression"


def test_reachable_gateway_real_drift_still_requires_recapture(catalog, no_source_recheck):
    agent, principal, cat = catalog
    frozen = cat.binding(agent)
    cat.description = "目录已漂移：同一工具的新规范"  # 真实漂移，schema 相同但 spec_digest 不同
    result = asyncio.run(preflight(agent, principal, case_of(frozen)))
    assert result["status"] == "recapture_required" and result["compatible"] is False
    assert result["reason_codes"] == ["TOOL_SOURCE_OR_POLICY_CHANGED"]
    assert result["next_action"] == "capture_current_candidate"


def test_unreachable_gateway_keeps_local_registry_fallback(catalog, no_source_recheck):
    agent, principal, cat = catalog
    cat.reachable = False
    frozen = tool_evidence.current_binding(agent)
    result = asyncio.run(preflight(agent, principal, case_of(frozen)))
    assert result["status"] == "ready" and result["compatible"] is True


def test_unreachable_gateway_still_rejects_other_catalog_binding(catalog, no_source_recheck):
    agent, principal, cat = catalog
    frozen = cat.binding(agent)
    cat.reachable = False
    result = asyncio.run(preflight(agent, principal, case_of(frozen)))
    assert result["status"] == "recapture_required" and result["compatible"] is False
    assert "TOOL_SOURCE_OR_POLICY_CHANGED" in result["reason_codes"]
