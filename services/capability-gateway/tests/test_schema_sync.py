"""F3 切片1：手动 Schema 同步 → 不可变快照 + 参数级 diff → 评审确认/拒绝。

覆盖判据 F3-MCP-01..03 的软件面（API 级证据由父单 lane E2E 另行产出）：
- 同步由显式动作触发，真实拉取 active 版本的 server manifest（Upstream 替身走真实 httpx 路径）
- 快照不可变：同 id 不可再写、评审只改状态与评审字段、重复同步产生新行而非改写旧行
- diff 三分类（added / changed 参数级 / removed）由服务端计算，基线为最近确认快照
- 评审 confirm 才更新匹配能力 inputSchema；reject 保持旧版
- 探活失败 / manifest 不合规不产生半写快照
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from gateway_testkit import CONNECTOR_URL, Upstream

from capability_gateway import connectors, main, state
from capability_gateway.catalog import SchemaSyncRecord
from capability_gateway.registry import Capability

c = TestClient(main.app)
REG = {"name": "mcp-sync", "endpoint": CONNECTOR_URL, "protocol": "rest", "system": "sync", "version": "1"}
ALPHA = {
    "name": "sync.alpha",
    "annotations": {"readOnlyHint": True},
    "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
}
BETA = {"name": "sync.beta", "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object", "properties": {}}}
OLD_SCHEMA = {"type": "object", "properties": {"q": {"type": "string"}}}


@pytest.fixture
def synced(up: Upstream) -> Upstream:
    """登记并激活连接器；挂一条由它承载、名字与 manifest 工具匹配的能力（确认评审后 inputSchema 可被改写）。"""
    up.manifest = [dict(ALPHA), dict(BETA)]
    assert c.post("/mcp/servers", json=REG).status_code == 201
    state.catalog._caps["cap.sync.one"] = Capability(
        id="cap.sync.one", name="sync.alpha", description="同步测试用工具", input_schema=dict(OLD_SCHEMA), connector="mcp-sync"
    )
    return up


def test_diff_tools_three_classes_and_param_level() -> None:
    baseline = [
        {"name": "a", "inputSchema": {"type": "object", "properties": {"x": {"type": "string"}, "gone": {"type": "string"}}, "required": ["x"]}},
        {"name": "b", "inputSchema": {"type": "object", "properties": {}}},
    ]
    incoming = [
        {"name": "a", "inputSchema": {"type": "object", "properties": {"x": {"type": "integer"}, "fresh": {"type": "boolean"}}, "required": []}},
        {"name": "c", "inputSchema": {"type": "object", "properties": {}}},
    ]
    diff = connectors.diff_tools(baseline, incoming)
    assert [t["name"] for t in diff["added"]] == ["c"]
    assert [t["name"] for t in diff["removed"]] == ["b"]
    changed = {t["name"]: t["changes"] for t in diff["changed"]}["a"]
    kinds = {(ch["param"], ch["kind"]) for ch in changed}
    assert ("x", "type_changed") in kinds
    assert ("x", "required_changed") in kinds
    assert ("fresh", "param_added") in kinds
    assert ("gone", "param_removed") in kinds
    assert diff["baseline_empty"] is False
    assert connectors.diff_tools([], incoming)["baseline_empty"] is True


async def test_sync_creates_immutable_pending_snapshot(synced: Upstream) -> None:
    first = c.post("/mcp/servers/mcp-sync/schema-sync")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["status"] == "pending" and len(body["tools_digest"]) == 64
    assert {t["name"] for t in body["tools"]} == {"sync.alpha", "sync.beta"}
    assert body["diff"]["baseline_empty"] is True  # 无确认基线（首次同步）
    assert body["connector_version"] == "1" and body["reviewed_by"] is None

    # 再次同步 → 新行；旧行内容不变（不可变）
    synced.manifest.append({"name": "sync.gamma", "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object"}})
    second = c.post("/mcp/servers/mcp-sync/schema-sync").json()
    assert second["id"] != body["id"] and second["tools_digest"] != body["tools_digest"]
    rows = c.get("/mcp/servers/mcp-sync/schema-sync").json()
    assert [r["id"] for r in rows] == [body["id"], second["id"]]
    assert rows[0]["tools"] == body["tools"] and rows[0]["tools_digest"] == body["tools_digest"]
    assert [t["name"] for t in second["diff"]["added"]] == ["sync.gamma"]

    # 同 id 不可再写（存储层拒绝原地覆盖）
    with pytest.raises(KeyError):
        await state.catalog.create_schema_sync(SchemaSyncRecord(**body))


async def test_review_confirm_applies_and_reject_keeps(synced: Upstream) -> None:
    sync = c.post("/mcp/servers/mcp-sync/schema-sync").json()
    # 评审对象不一致（乐观并发）→ 409，不产生任何写入
    stale = c.post("/mcp/servers/mcp-sync/schema-sync/review", json={"decision": "confirm", "expected_sync_id": "nope"})
    assert stale.status_code == 409 and stale.json()["code"] == "schema_sync_stale"
    assert c.get("/mcp/servers/mcp-sync/schema-sync").json()[0]["status"] == "pending"

    # reject：保持旧版——能力 inputSchema 不动，快照状态 rejected，评审人可读
    rejected = c.post(
        "/mcp/servers/mcp-sync/schema-sync/review",
        json={"decision": "reject", "expected_sync_id": sync["id"], "note": "暂不采纳"},
        headers={"X-Operator": "alice"},
    )
    assert rejected.status_code == 200 and rejected.json()["sync"]["status"] == "rejected"
    assert rejected.json()["updated_capability_ids"] == []
    assert rejected.json()["sync"]["reviewed_by"] == "alice"
    assert state.catalog._caps["cap.sync.one"].input_schema == OLD_SCHEMA

    # 已评审的快照不能再评审（409）
    again = c.post("/mcp/servers/mcp-sync/schema-sync/review", json={"decision": "confirm", "expected_sync_id": sync["id"]})
    assert again.status_code == 409

    # 第二次同步（参数变化）+ confirm：匹配工具的 inputSchema 写入能力定义；评审字段齐全
    synced.manifest[0] = {**ALPHA, "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}, "limit": {"type": "integer"}}}}
    fresh = c.post("/mcp/servers/mcp-sync/schema-sync").json()
    confirmed = c.post("/mcp/servers/mcp-sync/schema-sync/review", json={"decision": "confirm", "expected_sync_id": fresh["id"]})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["sync"]["status"] == "confirmed"
    assert confirmed.json()["sync"]["reviewed_by"] == "gateway-admin"  # 无操作者头时的如实缺省
    assert "cap.sync.one" in confirmed.json()["updated_capability_ids"]
    assert state.catalog._caps["cap.sync.one"].input_schema["properties"].keys() == {"q", "limit"}
    # 快照内容仍与同步时逐字一致（评审不改内容）
    assert confirmed.json()["sync"]["tools"] == fresh["tools"]
    assert confirmed.json()["sync"]["tools_digest"] == fresh["tools_digest"]


async def test_sync_unreachable_produces_no_half_write(synced: Upstream) -> None:
    synced.connector_down = True
    r = c.post("/mcp/servers/mcp-sync/schema-sync")
    assert r.status_code == 409 and r.json()["code"] == "connector_unreachable"
    assert c.get("/mcp/servers/mcp-sync/schema-sync").json() == []
    # 未知连接器 → 404
    assert c.post("/mcp/servers/nope/schema-sync").status_code == 404
    assert c.get("/mcp/servers/nope/schema-sync").status_code == 404


async def test_sync_rejects_noncompliant_manifest(synced: Upstream) -> None:
    synced.manifest.append({"name": "sync.wipe", "risk_level": "write_high"})  # 缺 dry_run/idempotency/compensate
    r = c.post("/mcp/servers/mcp-sync/schema-sync")
    assert r.status_code == 409 and r.json()["code"] == "tool_spec_violation"
    assert c.get("/mcp/servers/mcp-sync/schema-sync").json() == []
