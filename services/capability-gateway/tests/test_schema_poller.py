"""F4 切片1：MCP Schema 定时轮询（F3 Q5 留项）。

覆盖：
- 默认关闭（GATEWAY_SCHEMA_SYNC_INTERVAL_S=0，启用时最小 60 秒）；
- 真实拉取 manifest → 仅当 tools_digest 变化时建 pending 快照（复用 diff_tools / create_schema_sync）；
- 幂等：同 digest 的 pending 快照不重复创建；与最近快照一致时不再建；
- 与探活两层分离：定时同步不改 health / manifest_hash / activated_manifest_hash / last_probe_at / 工具表 / 能力定义；
- 失败如实且无半写：不可达、manifest 不合规都只跳过本轮（warning），不产生快照行。
"""

from __future__ import annotations

import asyncio
import logging

import pytest
from fastapi.testclient import TestClient
from gateway_testkit import CONNECTOR_URL, Upstream

from capability_gateway import config, connectors, main, schema_poller, state

c = TestClient(main.app)
REG = {"name": "mcp-poll", "endpoint": CONNECTOR_URL, "protocol": "rest", "system": "poll", "version": "1"}
ALPHA = {
    "name": "poll.alpha",
    "annotations": {"readOnlyHint": True},
    "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
}
BETA = {"name": "poll.beta", "annotations": {"readOnlyHint": True}, "inputSchema": {"type": "object", "properties": {}}}


@pytest.fixture
def active(up: Upstream) -> Upstream:
    """登记并激活一个可探活成功的连接器（登记时探活即写入 manifest_hash / activated_manifest_hash）。"""
    up.manifest = [dict(ALPHA), dict(BETA)]
    assert c.post("/mcp/servers", json=REG).status_code == 201
    assert c.get("/mcp/servers/mcp-poll").json()[0]["status"] == "active"
    return up


def snapshots() -> list[dict[str, object]]:
    response = c.get("/mcp/servers/mcp-poll/schema-sync")
    assert response.status_code == 200, response.text
    return response.json()


def test_disabled_by_default_and_minimum_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "SCHEMA_SYNC_INTERVAL_S", 0.0)
    assert schema_poller.enabled() is False
    monkeypatch.setattr(config, "SCHEMA_SYNC_INTERVAL_S", 5.0)
    assert schema_poller.enabled() is True
    assert schema_poller.interval_seconds() == 60.0  # 启用时最小 60 秒，不接受更短周期
    assert schema_poller.interval_seconds(90) == 90.0
    assert schema_poller.interval_seconds(0) == 60.0


async def test_poll_creates_snapshot_only_on_digest_change(active: Upstream) -> None:
    first = await schema_poller.poll_all()
    mine = [record for record in first if record.connector == "mcp-poll"]
    assert len(mine) == 1, [record.connector for record in first]
    record = mine[0]
    assert record.status == "pending" and len(record.tools_digest) == 64
    assert record.connector_version == "1"
    assert {tool["name"] for tool in record.tools} == {"poll.alpha", "poll.beta"}
    assert record.diff["baseline_empty"] is True  # 从未同步：首次同步基线为空
    assert record.base_manifest_hash is not None  # 记录同步时的激活基线（只读引用，不回写）

    # 同一 manifest 再轮询 → 不再建（幂等，不刷屏）
    assert [r.connector for r in await schema_poller.poll_all()] == []
    assert len(snapshots()) == 1

    # manifest 变化 → 新 pending 快照，diff 相对上一条快照（参数级）
    active.manifest = [ALPHA | {"inputSchema": {"type": "object", "properties": {"q": {"type": "string"}, "limit": {"type": "integer"}}}}]
    created = [r for r in await schema_poller.poll_all() if r.connector == "mcp-poll"]
    assert len(created) == 1
    assert created[0].id != record.id and created[0].tools_digest != record.tools_digest
    changed = {item["name"]: item["changes"] for item in created[0].diff["changed"]}
    assert [change["param"] for change in changed["poll.alpha"]] == ["limit"]
    assert [item["name"] for item in created[0].diff["removed"]] == ["poll.beta"]
    rows = snapshots()
    assert [row["id"] for row in rows] == [record.id, created[0].id]
    assert rows[0]["tools_digest"] == record.tools_digest  # 旧快照内容不被轮询改写

    # 用户确认后 manifest 未变 → 已确认 digest 不再产生新快照
    reviewed = c.post("/mcp/servers/mcp-poll/schema-sync/review", json={"decision": "confirm", "expected_sync_id": created[0].id})
    assert reviewed.status_code == 200, reviewed.text
    assert [r.connector for r in await schema_poller.poll_all()] == []
    assert len(snapshots()) == 2


async def test_poll_does_not_touch_probe_layer(active: Upstream) -> None:
    before = await state.catalog.active_connector("mcp-poll")
    tools_before = await state.catalog.connector_tools("mcp-poll", "1")
    caps_before = [(cap.id, cap.input_schema, cap.row_version) for cap in await state.catalog.list_all()]
    assert before is not None and before.manifest_hash is not None
    await schema_poller.poll_all()
    after = await state.catalog.active_connector("mcp-poll")
    assert after is not None
    # 两层分离：探活健康字段与 manifest 哈希/激活基线/探活时间/错误全部不变
    for field in ("health", "consecutive_failures", "manifest_hash", "activated_manifest_hash", "last_probe_at", "last_error"):
        assert getattr(after, field) == getattr(before, field), field
    assert [t.spec for t in await state.catalog.connector_tools("mcp-poll", "1")] == [t.spec for t in tools_before]
    # 能力定义与行版本不受定时同步影响（评审确认才生效）
    assert [(cap.id, cap.input_schema, cap.row_version) for cap in await state.catalog.list_all()] == caps_before


async def test_poll_unreachable_skips_without_half_write(active: Upstream, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="capability_gateway.schema_poller")
    active.connector_down = True
    created = [r for r in await schema_poller.poll_all() if r.connector == "mcp-poll"]
    assert created == [] and snapshots() == []
    assert any("mcp-poll" in message for message in caplog.messages)
    # 探活健康字段不被定时同步改写（失败也不写）
    cv = await state.catalog.active_connector("mcp-poll")
    assert cv is not None and cv.consecutive_failures == 0 and cv.health == "up"


async def test_poll_noncompliant_manifest_skips_without_snapshot(active: Upstream, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="capability_gateway.schema_poller")
    active.manifest = [dict(ALPHA), {"name": "poll.wipe", "risk_level": "write_high"}]  # 缺 dry_run/idempotency/compensate
    created = [r for r in await schema_poller.poll_all() if r.connector == "mcp-poll"]
    assert created == [] and snapshots() == []
    assert any("non-compliant" in message for message in caplog.messages)


async def test_poll_is_idempotent_against_existing_pending_with_same_digest(active: Upstream) -> None:
    # 手动同步先建一条 pending；定时轮询看到同 digest 时不再创建
    manual = c.post("/mcp/servers/mcp-poll/schema-sync")
    assert manual.status_code == 200, manual.text
    digest = manual.json()["tools_digest"]
    assert digest == connectors.manifest_hash(active.manifest)
    assert [r.connector for r in await schema_poller.poll_all()] == []
    assert len(snapshots()) == 1


async def test_lifespan_starts_poller_only_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """main.py lifespan：interval=0（默认）不建任务；>0 时按配置值启动，并在退出时取消。"""
    from fastapi.testclient import TestClient

    started: list[float] = []

    async def fake_run_poller(interval: float) -> None:
        started.append(interval)
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            started.append(-1.0)
            raise

    monkeypatch.setattr(schema_poller, "run_poller", fake_run_poller)
    monkeypatch.setattr(config, "SCHEMA_SYNC_INTERVAL_S", 0.0)
    with TestClient(main.app):
        pass
    assert started == []  # 默认关闭：行为与只支持手动同步时一致

    monkeypatch.setattr(config, "SCHEMA_SYNC_INTERVAL_S", 45.0)
    with TestClient(main.app):
        pass
    assert started[0] == 45.0  # 原值传入（run_poller 内部再夹到最小 60 秒）
    assert -1.0 in started  # 退出时任务被取消
