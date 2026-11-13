"""MCP Schema 定时轮询（F4 切片1，F3 Q5 留项）：周期性把 active 连接器的 manifest 变成待评审的 pending 快照。

行为约定（`GATEWAY_SCHEMA_SYNC_INTERVAL_S`，默认 0=关闭，启用时最小 60 秒；main.py lifespan 只在 >0 时启动本任务）：

- 每轮遍历 active 连接器，真实拉取 manifest（复用 ``connectors.fetch_manifest``：REST ``GET /tools`` / MCP ``tools/list``）；
- 与最近一条快照的 ``tools_digest`` 比较，**仅当不同**才落一条 pending 不可变快照
  （复用 ``connectors.schema_sync_record`` → ``diff_tools`` 与 ``catalog.create_schema_sync``，与手动同步同一实现）；
- 幂等：同一连接器已有 pending 快照且 digest 相同、或 digest 与最近一条快照（已确认/已拒绝）相同 → 不重复创建；
- 与探活解耦（B3-R2 两层分离）：本模块只读 manifest，从不调用 ``probe``/``save_probe``，
  因此不改变 ``health`` / ``consecutive_failures`` / ``manifest_hash`` / ``activated_manifest_hash`` / ``last_probe_at``；
- 失败如实且无半写：不可达、manifest 不合规、任何异常都只跳过本次并记 warning；快照只经一次 ``create_schema_sync`` 写入，
  不会出现部分字段的快照行，也不影响既有能力定义（评审确认才生效）。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from capability_gateway import config, connectors, state
from capability_gateway.catalog import ConnectorVersion, SchemaSyncRecord
from capability_gateway.spec import validate_tool

log = logging.getLogger("capability_gateway.schema_poller")

MIN_INTERVAL_S = 60.0  # 启用定时同步时的最小周期：避免把轮询退化成对上游的高频拉取


def enabled() -> bool:
    """默认关闭（0）：生产/测试不启用定时同步，行为与只有手动同步时完全一致。"""
    return config.SCHEMA_SYNC_INTERVAL_S > 0


def interval_seconds(value: float | None = None) -> float:
    """实际生效周期：配置值 >0 时取 max(配置值, 60)；配置值 <=0 时返回 60（调用方须先用 ``enabled()`` 判断）。"""
    raw = config.SCHEMA_SYNC_INTERVAL_S if value is None else value
    return raw if raw >= MIN_INTERVAL_S else MIN_INTERVAL_S


async def sync_connector(cv: ConnectorVersion) -> SchemaSyncRecord | None:
    """对单个连接器做一次定时同步；无变化/失败返回 None（不产生任何写入）。"""
    try:
        manifest: list[dict[str, Any]] = await connectors.fetch_manifest(cv)
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as e:
        log.warning("schema poller: connector '%s' unreachable, skipping this round: %s: %s", cv.name, type(e).__name__, e)
        return None
    bad = [err for tool in manifest for err in validate_tool(tool, manifest)]
    if bad:
        log.warning("schema poller: connector '%s' manifest is non-compliant, skipping: %s", cv.name, "; ".join(bad)[:300])
        return None
    digest = connectors.manifest_hash(manifest)
    history = await state.catalog.list_schema_syncs(cv.name)
    if any(record.status == "pending" and record.tools_digest == digest for record in history):
        return None  # 幂等：同一 digest 已在待评审队列里，不重复刷屏
    if history and history[-1].tools_digest == digest:
        return None  # 与最近一条快照（已确认或已拒绝）一致：没有变化
    record = connectors.schema_sync_record(cv, manifest, history)
    await state.catalog.create_schema_sync(record)
    log.info("schema poller: pending schema snapshot %s for connector '%s' (digest %s)", record.id, cv.name, record.tools_digest)
    return record


async def poll_all() -> list[SchemaSyncRecord]:
    """一轮全量轮询；返回本轮新建的 pending 快照（供验收/测试断言）。"""
    created: list[SchemaSyncRecord] = []
    for cv in await state.catalog.list_connectors():
        if cv.status != "active":
            continue  # 只同步 active 版本：inactive 版本没有可评审的线上 schema
        try:
            record = await sync_connector(cv)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 —— 后台任务不能因单个连接器失败退出
            log.warning("schema poller: connector '%s' failed, skipping this round: %s", cv.name, e)
            continue
        if record is not None:
            created.append(record)
    return created


async def run_poller(interval_s: float) -> None:
    """后台循环（照 ``connectors.run_prober`` 的模式）：单次失败只记 warning，不退出任务。"""
    delay = interval_seconds(interval_s)
    while True:
        try:
            await poll_all()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("schema poller: %s", e)
        await asyncio.sleep(delay)
