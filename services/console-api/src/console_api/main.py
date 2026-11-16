"""Agent Console 后端（Console API，默认端口 8081）。

独立服务、独立库表，承担运营侧控制面：
- Agent 生命周期：草稿 → 发布（评测闸门 + 灰度）→ 放量 / 回滚 → 可见性；发布、灰度、回滚都先同步到 Runtime 的
  /admin 接口，Runtime 成功后才改 Console 侧状态（失败返回 502）；
- 节点控制面：Runtime 节点注册、心跳、指令下发（reload_config / reload_skills / graceful_restart / switch_model）；
  S9.8 起节点接口只接受 ai-node-svc 服务令牌（console_api.node_auth），指令持久化在 t_console_node_command，
  带 id 与回执、拉取不清空队列；``POST /skills/push`` 生成 reload_skills 指令；
- Skill 商店（S9）：评测回放编排 ``POST /skills/{n}/versions/{v}/eval``（console_api.skill_eval）；审核页转发
  ``GET /skills?status=&name=``、``GET /skills/{n}/versions/{v}``、``POST .../approve``、``POST .../revoke {reason}``
  到能力网关（用户令牌取 ``X-AI-User-Token``，否则 ``Authorization: Bearer``；Cedar 判定与禁自批在网关）。前端经
  ``/console/*`` 代理访问（代理去掉 /console 前缀）；
- 路由表：Agent 与节点组的绑定权重，供 APISIX 路由插件拉取（ADR-0003）；
- 审计：所有变更操作记录操作者、租户、动作与对象。
Agent、版本、可见性、归属、审计、节点指令、节点注册、心跳与绑定均存 Console 库。
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, cast

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from ai_contract.execution_constraints import validate_config as validate_execution_constraints
from console_api import (
    agent_preflight,
    audit_snapshots,
    builder_cancelled_stop,
    builder_capabilities,
    builder_confirmation_bridge_v1,
    builder_conversation,
    builder_conversation_start,
    builder_create_model_profiles,
    builder_debug,
    builder_discovery,
    builder_evaluation_principal_v1,
    builder_managed_agent,
    builder_managed_process,
    builder_managed_terminal_recovery_api,
    builder_managed_tools,
    builder_model_profiles,
    builder_planning_context,
    builder_quality,
    builder_rag_candidates,
    builder_rag_profiles,
    builder_semantic_runtime_v5,
    builder_semantic_service_v1,
    builder_sessions,
    builder_version_fork,
    builder_workflow,
    capability_catalog,
    directory,
    draft_debug_proxy,
    draft_service,
    eval_gate,
    feedback_metrics,
    gateway_client,
    isolated_alerts,
    isolated_node_control,
    lifecycle_batches,
    node_auth,
    owner_metrics,
    quality_gate,
    rag_mounts,
    recovery_drills,
    resource_mounts,
    routing_auth,
    runtime_client,
    skill_eval,
    tenant_governance,
    trace_metrics,
)
from console_api.auth import Operator, Role, assert_assigned, require
from console_api.db import (
    Agent,
    AgentVersion,
    Audit,
    Node,
    NodeBinding,
    NodeCommand,
    NodeGroup,
    SessionLocal,
    UserAgent,
    Visibility,
    init_db,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """启动时校验生产基线（CONSOLE_ENV=prod 要求 langfuse 评测闸门），再把 Console 库升级到最新迁移版本。"""
    eval_gate.validate_for_production()
    if os.environ.get("CONSOLE_ENV", "dev") == "prod" and node_auth.production_problems():
        raise RuntimeError("CONSOLE_ENV=prod 节点鉴权基线未满足：" + "；".join(node_auth.production_problems()))
    await init_db()
    await recovery_drills.start()
    try:
        yield
    finally:
        await recovery_drills.stop()


app = FastAPI(title="AI Capability Platform · Console API", version="0.1.0", lifespan=lifespan)


@app.exception_handler(StaleDataError)
async def snapshot_changed_handler(request: Request, exc: StaleDataError) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={
            "detail": (
                "snapshot changed concurrently; Runtime may have accepted the previous snapshot; "
                "read both states and create a new version before retrying"
            )
        },
    )


app.include_router(isolated_alerts.router)
app.include_router(isolated_node_control.router)
app.include_router(directory.router)
app.include_router(capability_catalog.router)
app.include_router(agent_preflight.router)
app.include_router(draft_debug_proxy.router)
app.include_router(lifecycle_batches.router)
app.include_router(tenant_governance.router)
app.include_router(recovery_drills.router)
app.include_router(resource_mounts.router)
app.include_router(trace_metrics.router)
app.include_router(feedback_metrics.router)
app.include_router(owner_metrics.router)
app.include_router(builder_discovery.router)
app.include_router(builder_sessions.router)
app.include_router(builder_semantic_service_v1.router)
app.include_router(builder_conversation.router)
app.include_router(builder_cancelled_stop.router)
app.include_router(builder_capabilities.router)
app.include_router(builder_planning_context.router)
app.include_router(builder_quality.router)
app.include_router(builder_workflow.router)
app.include_router(builder_model_profiles.router)
app.include_router(builder_create_model_profiles.router)
app.include_router(builder_rag_profiles.router)
from . import builder_tool_compatibility_api_v1
app.include_router(builder_tool_compatibility_api_v1.router)
from . import builder_execution_preflight_v1
app.include_router(builder_execution_preflight_v1.router)
from . import quality_denials_v1
app.include_router(quality_denials_v1.router)
app.include_router(builder_rag_candidates.router)
app.include_router(builder_conversation_start.router)
app.include_router(builder_version_fork.router)
app.include_router(builder_debug.router)
app.include_router(builder_managed_agent.router)
app.include_router(builder_managed_tools.router)
app.include_router(builder_managed_terminal_recovery_api.router)
app.include_router(builder_managed_process.router)
from . import capability_catalog_proxy_v1  # C批C1：能力目录转发（/mcp/servers、/capabilities、capability-bindings、POST /skills）
app.include_router(capability_catalog_proxy_v1.router)
from . import capability_factory_f3_proxy_v1  # F3：Schema 同步评审 / 调用测试台 / Skill 沙箱试跑转发
app.include_router(capability_factory_f3_proxy_v1.router)
HEARTBEAT_TIMEOUT_S = int(os.environ.get("HEARTBEAT_TIMEOUT_S", "90"))  # 超过该秒数未心跳的节点从路由表剔除

NodeToken = Depends(node_auth.require_node)  # 节点接口：ai-node-svc 服务令牌（S9.8）

Subject = Annotated[str, Field(max_length=128)]


def _audit(
    s: AsyncSession, op: Operator, action: str, obj: str, detail: dict[str, Any] | None = None, *, agent_id: str | None = None
) -> None:
    """Append server-bound resource identity; display strings are never authorization keys."""
    payload = dict(detail or {})
    payload.pop("_resource", None)
    if agent_id is not None:
        payload["_resource"] = {"protocol": "console-audit-resource-v1", "kind": "agent", "agent_id": agent_id}
    s.add(Audit(actor=op.user, tenant_id=op.tenant, action=action, object=obj, detail=payload))


def _view(v: AgentVersion) -> dict[str, Any]:
    """版本快照的对外视图。"""
    return {
        "agent_id": v.agent_id,
        "version": v.version,
        "tenant": v.tenant_id,
        "status": v.status,
        "revision": v.revision,
        "system_prompt": v.system_prompt,
        "model_alias": v.model_alias,
        "harness": v.harness,
        "config": v.config,
        "eval_run_ref": v.eval_run_ref,
        "canary": {"percent": v.canary_percent, "allowlist": v.canary_allowlist},
    }


def _config_digest(version: AgentVersion) -> str:
    value = {
        "system_prompt": version.system_prompt,
        "model_alias": version.model_alias,
        "harness": version.harness,
        "config": version.config,
    }
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _audit_summary(version: AgentVersion) -> dict[str, Any]:
    return {
        "status": version.status,
        "model_alias": version.model_alias,
        "harness": version.harness,
        "config_digest": _config_digest(version),
        "canary_percent": version.canary_percent,
    }


async def _version(s: AsyncSession, op: Operator, agent_id: str, version: str, *, lock: bool = False) -> AgentVersion:
    """取本租户内的版本快照，不存在 404。"""
    q = select(AgentVersion).where(AgentVersion.tenant_id == op.tenant, AgentVersion.agent_id == agent_id, AgentVersion.version == version)
    if lock:
        q = q.with_for_update()
    v = (await s.execute(q)).scalars().first()
    if v is None:
        raise HTTPException(404)
    return v


async def _sync(
    method: str, path: str, op: Operator, json: dict[str, Any] | None = None, *, tenant_scoped: bool = True, user_token: str | None = None
) -> dict[str, Any]:
    """同步到 Runtime；失败映射为 502，调用方随之放弃本次 Console 侧变更。
    tenant_scoped：发布 / 放量 / 回滚带上 ?tenant_id=，版本属于其他租户时 Runtime 按不存在处理。"""
    params = {"tenant_id": op.tenant} if tenant_scoped else None
    try:
        if user_token is not None:
            return await runtime_client.call(method, path, user=op.user, tenant=op.tenant, json=json, params=params, user_token=user_token)
        return await runtime_client.call(method, path, user=op.user, tenant=op.tenant, json=json, params=params)
    except runtime_client.RuntimeSyncError as e:
        raise HTTPException(502, f"runtime sync failed: {e}") from e


async def _push_snapshot(op: Operator, snapshot: dict[str, Any]) -> None:
    """推送快照；409时必须重读同租户摘要并确认内容完全相同，才可恢复后续幂等发布。

    用于Runtime已成功、Console提交丢失的恢复；不同内容的不可变版本不能复用。
    """
    try:
        await runtime_client.call("POST", "/admin/agents", user=op.user, tenant=op.tenant, json=snapshot)
    except runtime_client.RuntimeSyncError as e:
        if e.status != 409:
            raise HTTPException(502, f"runtime sync failed: {e}") from e
        # A 409 may be an earlier committed snapshot; only identical content is safe to reuse.
        observed = await _sync("GET", f"/admin/agents/{snapshot['agent_id']}/versions/{snapshot['version']}/snapshot-digest", op)
        values = {k: snapshot[k] for k in ("system_prompt", "model_alias", "harness", "config")}
        expected = hashlib.sha256(
            json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()
        if observed.get("snapshot_digest") != expected or observed.get("tenant_id") != op.tenant:
            raise HTTPException(409, "Runtime already holds a different immutable snapshot") from e


# ---- Agent 生命周期 ----
AgentDraft = draft_service.AgentDraft


@app.post("/agents", status_code=201)
async def create_draft(body: AgentDraft, request: Request, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    """Form and assisted Builder share the same authorized draft application service."""
    return await draft_service.save_draft(body, request, op, session_factory=SessionLocal)


class PublishIn(BaseModel):
    """发布请求：评测结果 + 灰度参数。"""

    eval_run_ref: str | None = Field(default=None, max_length=128)  # Langfuse 评测运行引用
    eval_passed: bool | None = None  # 评测是否通过；不为 True 时发布被闸门拦截
    expected_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    canary_percent: int = Field(default=100, ge=0, le=100)  # 灰度流量百分比，100 为全量
    canary_allowlist: list[Subject] = Field(default_factory=list, max_length=1000)  # 灰度白名单主体（如 human:alice）

    expected_revision: int | None = Field(default=None, strict=True, ge=1)

    @field_validator("expected_revision")
    @classmethod
    def reject_null_revision(cls, value: int | None) -> int:
        if value is None:
            raise ValueError("expected_revision must be omitted or a positive integer")
        return value


@app.get("/agents/{agent_id}/eval-gate")
async def agent_eval_gate(agent_id: str, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    async with SessionLocal() as session:
        await assert_assigned(session, op, agent_id)
        exists = (await session.execute(select(Agent).where(Agent.agent_id == agent_id, Agent.tenant_id == op.tenant))).scalar_one_or_none()
        if exists is None:
            raise HTTPException(404)
    invalid = eval_gate.configuration_problems()
    if invalid:
        raise HTTPException(409, "invalid evaluation gate configuration: " + "; ".join(invalid))
    return eval_gate.policy_snapshot(agent_id)


async def _evaluate_release(v: AgentVersion, op: Operator, reference: str | None, passed: bool | None) -> dict[str, Any]:
    if eval_gate.MODE == "langfuse" and (reference or "").startswith("quality:"):
        return await eval_gate.evaluate(v.agent_id, v.version, reference, passed, op.tenant)
    if eval_gate.MODE == "formal" or (reference or "").startswith("quality:"):
        return await quality_gate.evaluate(
            v.agent_id, v.version, reference, tenant=op.tenant, user=op.user, expected_config_digest=_config_digest(v)
        )
    return await eval_gate.evaluate(v.agent_id, v.version, reference, passed, op.tenant)


async def _check_release(v: AgentVersion, op: Operator, reference: str | None, passed: bool | None) -> str | None:
    if eval_gate.MODE != "formal" and not (reference or "").startswith("quality:"):
        return await eval_gate.check(v.agent_id, v.version, reference, passed, op.tenant)
    result = await _evaluate_release(v, op, reference, passed)
    return str(result.get("reason") or "quality evidence verification failed") if result.get("status") != "passed" else None


@app.get("/agents/{agent_id}/versions/{version}/evaluation")
async def agent_evaluation(
    agent_id: str,
    version: str,
    response: Response,
    eval_run_ref: Annotated[str | None, Query(max_length=128)] = None,
    op: Operator = Depends(require(Role.ADMIN)),
) -> dict[str, Any]:
    """只读重算指定／已保存评测引用；不是历史发布证明或发布授权。"""
    response.headers["Cache-Control"] = "no-store"
    async with SessionLocal() as session:
        await assert_assigned(session, op, agent_id)
        row = await _version(session, op, agent_id, version)
        reference = eval_run_ref if eval_run_ref is not None else row.eval_run_ref
        stored = row.eval_run_ref
    result = await _evaluate_release(row, op, reference, None)
    if str(result["reason"]).startswith("evaluation run is for"):
        result["reason"] = "evaluation run agent/version mismatch"
    if result["status"] == "unavailable":
        result["reason"] = "evaluation source unavailable or incomplete; no partial statistics returned"
    return result | {
        "agent_id": agent_id,
        "version": version,
        "eval_run_ref": reference,
        "stored_eval_run_ref": stored,
        "policy": (eval_gate.policy_snapshot(agent_id) | (result.get("policy") or {}) | {"mode": "formal", "datasets": []})
        if result.get("source") == "runtime-quality-v1"
        else eval_gate.policy_snapshot(agent_id),
        "checked_at": datetime.now(UTC).isoformat(),
        "scope": "current_policy_read_only_recomputation_not_release_authorization",
    }


@app.post("/agents/{agent_id}/versions/{version}/publish", name="publish")
async def publish_endpoint(
    agent_id: str, version: str, body: PublishIn, request: Request, op: Operator = Depends(require(Role.ADMIN))
) -> dict[str, Any]:
    return await publish(agent_id, version, body, op, request)


async def publish(agent_id: str, version: str, body: PublishIn, op: Operator, request: Request | None = None) -> dict[str, Any]:
    """发布版本：评测闸门 → 推送快照并发布到 Runtime（带灰度参数）→ Console 侧标记 published。"""
    async with SessionLocal() as s:
        await assert_assigned(s, op, agent_id)
        await lifecycle_batches.assert_mutation_allowed(s, op, agent_id, version)
        v = await _version(s, op, agent_id, version, lock=True)
        if body.expected_revision is not None and v.revision != body.expected_revision:
            raise HTTPException(409, "version revision changed; read current version before release")
        if body.expected_digest is not None and _config_digest(v) != body.expected_digest:
            raise HTTPException(409, "frozen draft configuration changed")
        user_token = None
        try:
            validate_execution_constraints(v.config or {})
        except ValueError as exc:
            raise HTTPException(409, f"execution constraints invalid: {exc}") from exc
        if (v.config or {}).get("resource_mounts") != [] and "resource_mounts" in (v.config or {}):
            if request is None:
                raise HTTPException(403, "mounted resource publication requires explicit terminal user authorization; use single release")
            user_token = await resource_mounts.validate_config(v.config, op, request)
        if "synthetic_rag" in (v.config or {}) or "synthetic_rag_kb" in (v.config or {}):
            if request is None:
                raise HTTPException(403, "RAG publication requires terminal human authorization")
            # 与保存路径一致：只传**服务端读出的**待发布 config 作为快照载荷，不声明 agent_id/version 绑定。
            # Console 的版本行在 Console DB，Runtime 的 /v1/rag/kb/validate 无法解析该绑定
            # （实测 422 "declared agent version binding does not resolve"），跨服务绑定校验不可用；
            # 权威性由「config 取自服务端版本行而非请求体」保证。
            user_token = await rag_mounts.validate_config(v.config, op, request, agent={"config": v.config or {}})
        if builder_execution_preflight_v1.publish_gate_required({"config": v.config or {}}):
            if request is None:
                raise HTTPException(403, "selected tool publication requires terminal human authorization")
            await builder_execution_preflight_v1.assert_publish_fresh(agent_id, version, request, op)
        before = _audit_summary(v)
        # 评测闸门：对外放量（比例大于 0）必须通过；0% + 白名单为预发布，只供评测账号使用，不经闸门
        if body.canary_percent > 0:
            reason = await _check_release(v, op, body.eval_run_ref, body.eval_passed)
            if reason:
                raise HTTPException(409, f"publish gate: {reason}")  # 业务规则拒绝统一用 409
        elif not body.canary_allowlist:
            raise HTTPException(409, "pre-release (canary_percent=0) requires an allowlist of evaluators")
        snapshot = {"agent_id": agent_id, "version": version, "system_prompt": v.system_prompt, "model_alias": v.model_alias}
        await _push_snapshot(op, snapshot | {"harness": v.harness, "config": v.config, "tenant_id": op.tenant})
        publish_body = {
            "eval_run_ref": body.eval_run_ref,
            "eval_passed": True,
            "rollout_percent": body.canary_percent,
            "rollout_allowlist": body.canary_allowlist,
        }
        await _sync("POST", f"/admin/agents/{agent_id}/versions/{version}/publish", op, publish_body, user_token=user_token)
        v.status, v.eval_run_ref = "published", body.eval_run_ref
        v.canary_percent, v.canary_allowlist = body.canary_percent, list(body.canary_allowlist)
        _audit(
            s,
            op,
            "agent.publish",
            f"{agent_id}@{version}",
            {
                "before": before,
                "after": _audit_summary(v),
                "eval_run_ref": body.eval_run_ref,
                "canary": body.canary_percent,
                "eval_gate": eval_gate.policy_snapshot(agent_id),
                "eval_checked": body.canary_percent > 0,
            },
            agent_id=agent_id,
        )
        await s.commit()
        return _view(v)


class CanaryIn(BaseModel):
    """调整灰度：放量比例与白名单；从预发布（0%）放量时需附评测结果。"""

    percent: int = Field(ge=0, le=100)
    allowlist: list[Subject] = Field(default_factory=list, max_length=1000)
    eval_run_ref: str | None = Field(default=None, max_length=128)
    eval_passed: bool | None = None

    expected_revision: int | None = Field(default=None, strict=True, ge=1)

    @field_validator("expected_revision")
    @classmethod
    def reject_null_revision(cls, value: int | None) -> int:
        if value is None:
            raise ValueError("expected_revision must be omitted or a positive integer")
        return value


@app.put("/agents/{agent_id}/versions/{version}/canary")
async def set_canary(agent_id: str, version: str, body: CanaryIn, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    """灰度放量：调整已发布版本的比例与白名单（放量到 100 即成为稳定版）。"""
    async with SessionLocal() as s:
        await assert_assigned(s, op, agent_id)
        await lifecycle_batches.assert_mutation_allowed(s, op, agent_id, version)
        v = await _version(s, op, agent_id, version, lock=True)
        if body.expected_revision is not None and v.revision != body.expected_revision:
            raise HTTPException(409, "version revision changed; read current version before release")
        before_snapshot = audit_snapshots.release_snapshot(v, _config_digest(v))
        if v.status != "published":
            raise HTTPException(409, f"version status is {v.status}")
        if body.percent > 0 and (
            v.canary_percent == 0 or eval_gate.MODE == "formal" or (body.eval_run_ref or v.eval_run_ref or "").startswith("quality:")
        ):
            reason = await _check_release(v, op, body.eval_run_ref or v.eval_run_ref, body.eval_passed)
            if reason:
                raise HTTPException(409, f"publish gate: {reason}")
            v.eval_run_ref = body.eval_run_ref or v.eval_run_ref
        await _sync(
            "PUT",
            f"/admin/agents/{agent_id}/versions/{version}/rollout",
            op,
            {"percent": body.percent, "allowlist": body.allowlist, "eval_run_ref": body.eval_run_ref or v.eval_run_ref},
        )
        before = v.canary_percent
        v.canary_percent, v.canary_allowlist = body.percent, list(body.allowlist)
        _audit(
            s,
            op,
            "agent.canary",
            f"{agent_id}@{version}",
            {
                "before": before_snapshot,
                "after": audit_snapshots.release_snapshot(v, _config_digest(v)),
                "from": before,
                "to": body.percent,
                "eval_run_ref": v.eval_run_ref,
                "eval_gate": eval_gate.policy_snapshot(agent_id),
                "eval_checked": before == 0 and body.percent > 0,
            },
            agent_id=agent_id,
        )
        await s.commit()
        return _view(v)


@app.post("/agents/{agent_id}/versions/{version}/rollback")
async def rollback(agent_id: str, version: str, request: Request, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    """一键回滚：目标版本（曾发布过）置为全量稳定版，其余已发布版本置为 retired；先回滚 Runtime 再改 Console。

    selected 网关工具版本回滚为全量稳定版同样构成发布面变更：与 publish 一致，
    回滚前重跑 fresh 执行准入（B1交叉审 xreview-b1-server 修复项）。
    """
    async with SessionLocal() as s:
        await assert_assigned(s, op, agent_id)
        await lifecycle_batches.assert_mutation_allowed(s, op, agent_id, version)
        target = await _version(s, op, agent_id, version, lock=True)
        if target.status == "draft":
            raise HTTPException(409, "cannot roll back to a draft version")
        if target.canary_percent == 0:
            # 预发布版本（0% + 评测白名单）没有过评测闸门：不能借回滚直接成为全量稳定版，应走放量（过闸门）
            raise HTTPException(409, "cannot roll back to a pre-release version; promote it via canary (evaluation gate)")
        if builder_execution_preflight_v1.publish_gate_required({"config": target.config or {}}):
            await builder_execution_preflight_v1.assert_publish_fresh(agent_id, version, request, op)
        q = select(AgentVersion).where(
            AgentVersion.tenant_id == op.tenant, AgentVersion.agent_id == agent_id, AgentVersion.status == "published"
        )
        affected = list((await s.execute(q.with_for_update())).scalars())
        if not any(row.id == target.id for row in affected):
            affected.append(target)
        before = audit_snapshots.rollback_snapshot(
            audit_snapshots.release_snapshot(target, _config_digest(target)),
            [audit_snapshots.release_snapshot(row, _config_digest(row)) for row in affected],
        )
        await _sync("POST", f"/admin/agents/{agent_id}/versions/{version}/rollback", op)
        retired = []
        for v in affected:
            if v.id != target.id:
                v.status = "retired"
                retired.append(v.version)
        target.status, target.canary_percent, target.canary_allowlist = "published", 100, []
        after = audit_snapshots.rollback_snapshot(
            audit_snapshots.release_snapshot(target, _config_digest(target)),
            [audit_snapshots.release_snapshot(row, _config_digest(row)) for row in affected],
        )
        _audit(s, op, "agent.rollback", f"{agent_id}@{version}", {"retired": retired, "before": before, "after": after}, agent_id=agent_id)
        await s.commit()
    return {"agent_id": agent_id, "active_version": version, "retired": retired}


@app.get("/agents")
async def list_agents(op: Operator = Depends(require(Role.ADMIN))) -> list[dict[str, Any]]:
    """本租户全部版本快照。"""
    async with SessionLocal() as s:
        q = select(AgentVersion).where(AgentVersion.tenant_id == op.tenant).order_by(AgentVersion.id)
        if op.role == Role.ADMIN:
            assigned = select(UserAgent.agent_id).where(UserAgent.tenant_id == op.tenant, UserAgent.user == op.user)
            q = q.where(AgentVersion.agent_id.in_(assigned))
        return [_view(v) for v in (await s.execute(q)).scalars()]


class AgentAdminsIn(BaseModel):
    model_config = {"extra": "forbid"}
    users: list[Annotated[str, Field(strict=True, min_length=1, max_length=128, pattern=r"^[^\s\x00-\x1f\x7f]+$")]] = Field(max_length=1000)


@app.get("/agents/{agent_id}/admins")
async def list_agent_admins(agent_id: str, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    async with SessionLocal() as session:
        agent = (await session.execute(select(Agent).where(Agent.tenant_id == op.tenant, Agent.agent_id == agent_id))).scalar_one_or_none()
        if agent is None:
            raise HTTPException(404)
        users = (
            (
                await session.execute(
                    select(UserAgent.user)
                    .where(
                        UserAgent.tenant_id == op.tenant,
                        UserAgent.agent_id == agent_id,
                    )
                    .order_by(UserAgent.user)
                )
            )
            .scalars()
            .all()
        )
    return {"agent_id": agent_id, "users": users}


@app.put("/agents/{agent_id}/admins")
async def replace_agent_admins(agent_id: str, body: AgentAdminsIn, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    users = sorted(set(body.users))
    async with SessionLocal() as session:
        await lifecycle_batches.assert_mutation_allowed(session, op, agent_id, "*")
        agent = (
            await session.execute(
                select(Agent)
                .where(
                    Agent.tenant_id == op.tenant,
                    Agent.agent_id == agent_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if agent is None:
            raise HTTPException(404)
        before_users = list(
            (
                await session.scalars(
                    select(UserAgent.user).where(UserAgent.tenant_id == op.tenant, UserAgent.agent_id == agent_id).order_by(UserAgent.user)
                )
            ).all()
        )
        await session.execute(delete(UserAgent).where(UserAgent.tenant_id == op.tenant, UserAgent.agent_id == agent_id))
        session.add_all([UserAgent(tenant_id=op.tenant, agent_id=agent_id, user=user) for user in users])
        _audit(
            session,
            op,
            "agent.assignment",
            agent_id,
            {"users": users, "before": {"users": before_users}, "after": {"users": users}},
            agent_id=agent_id,
        )
        await session.commit()
    return {"agent_id": agent_id, "users": users}


class VisibilityIn(BaseModel):
    """Agent 可见范围。"""

    groups: list[str] = Field(default_factory=list)  # 组织 / 部门
    roles: list[str] = Field(default_factory=list)  # 角色
    allowlist: list[str] = Field(default_factory=list)  # 指定用户


@app.put("/agents/{agent_id}/visibility")
async def set_visibility(agent_id: str, body: VisibilityIn, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    """设置 Agent 在门户中的可见范围。"""
    async with SessionLocal() as s:
        await assert_assigned(s, op, agent_id)
        await lifecycle_batches.assert_mutation_allowed(s, op, agent_id, "*")
        q = select(Visibility).where(Visibility.tenant_id == op.tenant, Visibility.agent_id == agent_id)
        vis = (await s.execute(q)).scalars().first() or Visibility(tenant_id=op.tenant, agent_id=agent_id)
        if os.environ.get("CONSOLE_VISIBILITY_RUNTIME_SYNC") == "1":
            await _sync("PUT", f"/admin/agents/{agent_id}/visibility", op, body.model_dump())
        before = {"groups": list(vis.groups or []), "roles": list(vis.roles or []), "allowlist": list(vis.allowlist or [])}
        vis.groups, vis.roles, vis.allowlist = body.groups, body.roles, body.allowlist
        s.add(vis)
        _audit(
            s,
            op,
            "permission.change",
            agent_id,
            {"before": before, "after": body.model_dump(), "runtime_sync": os.environ.get("CONSOLE_VISIBILITY_RUNTIME_SYNC") == "1"},
            agent_id=agent_id,
        )
        await s.commit()
    return body.model_dump()


# ---- 节点控制面 ----
class NodeRegister(BaseModel):
    """Runtime 节点注册信息。"""

    node_id: str = Field(min_length=1, max_length=128)
    topology: str = Field(default="central", pattern="^(central|hybrid|standalone)$")
    labels: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(default_factory=lambda: ["general"], max_length=50)
    version: str = Field(default="0", max_length=64)
    ready: bool = True
    boot_id: str | None = Field(default=None, max_length=64)


async def _upsert_node_state(
    session: AsyncSession,
    model: type[Node] | type[NodeBinding] | type[NodeGroup],
    values: dict[str, Any],
    updates: dict[str, Any],
    keys: list[str],
) -> None:
    if session.get_bind().dialect.name == "mysql":
        statement = mysql_insert(model).values(**values)
        await session.execute(statement.on_duplicate_key_update(**updates))
    else:
        statement_sqlite = sqlite_insert(model).values(**values)
        await session.execute(statement_sqlite.on_conflict_do_update(index_elements=keys, set_=updates))


@app.post("/nodes/register")
async def node_register(body: NodeRegister, _node: dict[str, Any] = NodeToken) -> dict[str, Any]:
    """节点启动时注册，返回心跳间隔（需节点服务令牌）。"""
    async with SessionLocal() as session:
        if await session.get(Node, body.node_id) is None:
            for label in sorted(set(body.labels)):
                await _upsert_node_state(
                    session, NodeGroup, {"name": label, "description": "", "created_at": datetime.now(UTC)}, {"name": label}, ["name"]
                )
        updates = {"topology": body.topology, "version": body.version, "last_seen": datetime.now(UTC), "ready": body.ready}
        if body.boot_id is not None:
            updates["boot_id"] = body.boot_id
        await _upsert_node_state(session, Node, body.model_dump() | updates | {"load": 0, "qps": 0}, updates, ["node_id"])
        await session.commit()
    return {"ok": True, "heartbeat_interval_s": 30}


class Heartbeat(BaseModel):
    """节点心跳负载。"""

    load: float = Field(default=0, ge=0, le=1, allow_inf_nan=False)
    qps: float = Field(default=0, ge=0, allow_inf_nan=False)
    version: str = Field(default="0", max_length=64)
    ready: bool = True


@app.post("/nodes/{node_id}/heartbeat")
async def heartbeat(node_id: str, body: Heartbeat, _node: dict[str, Any] = NodeToken) -> dict[str, Any]:
    """更新节点最近心跳与负载；未注册返回 404（节点据此重新注册）。"""
    async with SessionLocal() as session:
        node = await session.get(Node, node_id)
        if node is None:
            raise HTTPException(404, "register first")
        node.last_seen, node.load, node.qps, node.version = datetime.now(UTC), body.load, body.qps, body.version
        node.ready = body.ready
        await session.commit()
    return {"ok": True}


def _node_view(node: Node) -> dict[str, Any]:
    return {
        "node_id": node.node_id,
        "topology": node.topology,
        "labels": node.labels,
        "version": node.version,
        "last_seen": node.last_seen.isoformat(),
        "load": node.load,
        "qps": node.qps,
        "ready": node.ready,
        "boot_id": node.boot_id,
        "healthy": node.ready and (datetime.now(UTC) - node.last_seen).total_seconds() <= HEARTBEAT_TIMEOUT_S,
    }


@app.get("/nodes")
async def list_nodes(op: Operator = Depends(require(Role.TENANT_ADMIN))) -> list[dict[str, Any]]:
    async with SessionLocal() as session:
        return [_node_view(node) for node in (await session.execute(select(Node).order_by(Node.node_id))).scalars()]


@app.get("/node-groups")
async def list_node_groups(op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, list[str]]:
    async with SessionLocal() as session:
        groups: dict[str, list[str]] = {
            name: [] for name in (await session.execute(select(NodeGroup.name).order_by(NodeGroup.name))).scalars()
        }
        for node in (await session.execute(select(Node).order_by(Node.node_id))).scalars():
            for label in node.labels:
                groups.setdefault(label, []).append(node.node_id)
    return groups


class GroupDescriptionIn(BaseModel):
    description: str = Field(default="", max_length=500)


class GroupCreateIn(GroupDescriptionIn):
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


async def _lock_node_groups(session: AsyncSession, labels: list[str]) -> None:
    for label in sorted(set(labels)):
        result = await session.execute(update(NodeGroup).where(NodeGroup.name == label).values(name=label))
        if cast(CursorResult[Any], result).rowcount != 1:
            raise HTTPException(409, f"node group not found: {label}")


@app.get("/node-groups/details")
async def node_group_details(op: Operator = Depends(require(Role.TENANT_ADMIN))) -> list[dict[str, Any]]:
    async with SessionLocal() as session:
        nodes = list((await session.execute(select(Node).order_by(Node.node_id))).scalars())
        return [
            {
                "name": group.name,
                "description": group.description,
                "created_at": group.created_at.isoformat(),
                "nodes": [node.node_id for node in nodes if group.name in node.labels],
            }
            for group in (await session.execute(select(NodeGroup).order_by(NodeGroup.name))).scalars()
        ]


@app.post("/node-groups", status_code=201)
async def create_node_group(body: GroupCreateIn, op: Operator = Depends(require(Role.PLATFORM_ADMIN))) -> dict[str, str]:
    async with SessionLocal() as session:
        session.add(NodeGroup(name=body.name, description=body.description))
        _audit(session, op, "node_group.create", body.name, body.model_dump())
        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise HTTPException(409, "node group already exists") from exc
    return body.model_dump()


@app.put("/node-groups/{name}")
async def edit_node_group(name: str, body: GroupDescriptionIn, op: Operator = Depends(require(Role.PLATFORM_ADMIN))) -> dict[str, str]:
    async with SessionLocal() as session:
        await _lock_node_groups(session, [name])
        group = await session.get(NodeGroup, name)
        if group is None:
            raise HTTPException(409, f"node group not found: {name}")
        group.description = body.description
        _audit(session, op, "node_group.update", name, body.model_dump())
        await session.commit()
    return {"name": name, "description": body.description}


@app.delete("/node-groups/{name}")
async def delete_node_group(name: str, op: Operator = Depends(require(Role.PLATFORM_ADMIN))) -> dict[str, bool]:
    async with SessionLocal() as session:
        await _lock_node_groups(session, [name])
        if name == "general":
            raise HTTPException(409, "default group cannot be deleted")
        if any(name in node.labels for node in (await session.execute(select(Node))).scalars()):
            raise HTTPException(409, "group still has registered nodes")
        if any(name in binding.weights for binding in (await session.execute(select(NodeBinding))).scalars()):
            raise HTTPException(409, "group is referenced by an Agent binding")
        await session.delete(await session.get(NodeGroup, name))
        _audit(session, op, "node_group.delete", name)
        await session.commit()
    return {"ok": True}


class NodeGroupsIn(BaseModel):
    labels: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(min_length=1, max_length=50)


@app.put("/nodes/{node_id}/groups")
async def set_node_groups(node_id: str, body: NodeGroupsIn, op: Operator = Depends(require(Role.PLATFORM_ADMIN))) -> dict[str, Any]:
    async with SessionLocal() as session:
        node = await session.get(Node, node_id)
        if node is None:
            raise HTTPException(404, "node not found")
        await _lock_node_groups(session, body.labels)
        node.labels = sorted(set(body.labels))
        _audit(session, op, "node.groups", node_id, {"labels": node.labels})
        await session.commit()
        return _node_view(node)


def _command_view(cmd: NodeCommand) -> dict[str, Any]:
    return {
        "id": cmd.command_id,
        "node_id": cmd.node_id,
        "tenant_id": cmd.tenant_id,
        "authorization_role": cmd.authorization_role,
        "type": cmd.type,
        "args": cmd.args,
        "status": cmd.status,
        "result": cmd.result,
        "created_at": cmd.created_at.isoformat() if cmd.created_at else None,
        "acked_at": cmd.acked_at.isoformat() if cmd.acked_at else None,
    }


@app.get("/nodes/{node_id}/command-history")
async def command_history(
    node_id: str,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
    status: Literal["pending", "ok", "error", "unsupported"] | None = None,
    type: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
    op: Operator = Depends(require(Role.TENANT_ADMIN)),
) -> dict[str, Any]:
    query = select(NodeCommand).where(NodeCommand.node_id == node_id, NodeCommand.tenant_id == op.tenant)
    if before_id is not None:
        query = query.where(NodeCommand.id < before_id)
    if status is not None:
        query = query.where(NodeCommand.status == status)
    if type is not None:
        query = query.where(NodeCommand.type == type)
    async with SessionLocal() as session:
        rows = list((await session.execute(query.order_by(NodeCommand.id.desc()).limit(limit + 1))).scalars())
    response.headers["Cache-Control"] = "no-store"
    return {
        "tenant_id": op.tenant,
        "node_id": node_id,
        "items": [
            {
                "id": row.command_id,
                "node_id": row.node_id,
                "tenant_id": row.tenant_id,
                "type": row.type,
                "status": row.status,
                "created_by": row.created_by,
                "created_at": row.created_at.isoformat(),
                "acked_at": row.acked_at.isoformat() if row.acked_at else None,
            }
            for row in rows[:limit]
        ],
        "next_before_id": rows[limit - 1].id if len(rows) > limit else None,
        "order": "newest_first",
        "snapshot_guaranteed": False,
    }


@app.get("/nodes/{node_id}/commands")
async def pull_commands(node_id: str, _node: dict[str, Any] = NodeToken) -> list[dict[str, Any]]:
    """节点拉取待执行指令（按下发顺序）；拉取不清空，回执后才不再下发。"""
    async with SessionLocal() as s:
        q = select(NodeCommand).where(NodeCommand.node_id == node_id, NodeCommand.status == "pending").order_by(NodeCommand.id)
        return [_command_view(c) for c in (await s.execute(q)).scalars()]


@app.get("/nodes/{node_id}/commands/{command_id}/receipt")
async def node_command_receipt(node_id: str, command_id: str, _node: dict[str, Any] = NodeToken) -> dict[str, Any]:
    async with SessionLocal() as session:
        command = (
            await session.execute(select(NodeCommand).where(NodeCommand.node_id == node_id, NodeCommand.command_id == command_id))
        ).scalar_one_or_none()
        if command is None:
            raise HTTPException(404, "command not found")
        return _command_view(command)


class AckIn(BaseModel):
    """节点对一条指令的回执。"""

    status: str = Field(pattern="^(ok|error|unsupported)$")
    detail: dict[str, Any] = Field(default_factory=dict)


@app.post("/nodes/{node_id}/commands/{command_id}/ack")
async def ack_command(node_id: str, command_id: str, body: AckIn, _node: dict[str, Any] = NodeToken) -> dict[str, Any]:
    """节点回执：pending → ok / error / unsupported；重复回执幂等（返回首次结果）。"""
    async with SessionLocal() as s:
        await s.execute(
            update(NodeCommand)
            .where(NodeCommand.node_id == node_id, NodeCommand.command_id == command_id, NodeCommand.status == "pending")
            .values(status=body.status, result=body.detail, acked_at=datetime.now(UTC))
        )
        await s.commit()
        q = select(NodeCommand).where(NodeCommand.node_id == node_id, NodeCommand.command_id == command_id)
        cmd = (await s.execute(q)).scalars().first()
        if cmd is None:
            raise HTTPException(404, "command not found")
        return _command_view(cmd)


class CommandIn(BaseModel):
    """下发给节点的指令。"""

    type: str = Field(max_length=32)  # reload_config | reload_skills | graceful_restart | switch_model
    args: dict[str, Any] = Field(default_factory=dict)


async def _enqueue(s: AsyncSession, op: Operator, node_id: str, body: CommandIn) -> NodeCommand:
    isolated = getattr(app.state, "isolated_node_control", None)
    if isinstance(isolated, isolated_node_control.Store):
        with isolated.transaction(write=False) as control_db:
            if control_db.execute("SELECT 1 FROM nodes WHERE id=?", (node_id,)).fetchone():
                raise HTTPException(409, "isolated control node refuses legacy command ingress")
    if body.type == "graceful_restart" and op.role < Role.PLATFORM_ADMIN:
        raise HTTPException(403, "shared node restart requires PLATFORM_ADMIN")
    cmd = NodeCommand(
        command_id=str(uuid.uuid4()),
        node_id=node_id,
        tenant_id=op.tenant,
        type=body.type,
        args=body.args,
        status="pending",
        created_by=op.user,
        authorization_role=op.role.name,
    )
    s.add(cmd)
    _audit(s, op, "node.command", node_id, {"id": cmd.command_id} | body.model_dump())
    return cmd


@app.post("/nodes/{node_id}/commands", status_code=202)
async def push_command(node_id: str, body: CommandIn, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    """租户管理员向节点下发指令，进入队列等待节点拉取与回执。"""
    async with SessionLocal() as s:
        cmd = await _enqueue(s, op, node_id, body)
        await s.commit()
        q = select(func.count()).select_from(NodeCommand).where(NodeCommand.node_id == node_id, NodeCommand.status == "pending")
        queued = int((await s.execute(q)).scalar_one())
    return {"id": cmd.command_id, "queued": queued}


@app.get("/nodes/{node_id}/commands/{command_id}")
async def command_status(node_id: str, command_id: str, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    """查询一条指令的执行与回执状态（本租户下发的）。"""
    async with SessionLocal() as s:
        q = select(NodeCommand).where(
            NodeCommand.node_id == node_id, NodeCommand.command_id == command_id, NodeCommand.tenant_id == op.tenant
        )
        cmd = (await s.execute(q)).scalars().first()
    if cmd is None:
        raise HTTPException(404)
    return _command_view(cmd)


class BindingIn(BaseModel):
    """Agent 与节点组的绑定。"""

    node_group: str = Field(min_length=1, max_length=64)
    weight: int = Field(default=100, ge=1, le=100)


@app.put("/agents/{agent_id}/bindings")
async def bind(agent_id: str, body: list[BindingIn], op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    """覆盖设置 Agent 的节点组绑定。"""
    weights = {binding.node_group: binding.weight for binding in body}
    if len(weights) != len(body):
        raise HTTPException(422, "duplicate node groups")
    async with SessionLocal() as session:
        await _lock_node_groups(session, list(weights))
        await _upsert_node_state(
            session,
            NodeBinding,
            {"tenant_id": op.tenant, "agent_id": agent_id, "weights": weights},
            {"weights": weights},
            ["tenant_id", "agent_id"],
        )
        _audit(session, op, "agent.bindings", agent_id, weights, agent_id=agent_id)
        await session.commit()
    return weights


@app.get("/internal/routing")
async def service_routing_table(op: Operator = Depends(routing_auth.routing_operator)) -> dict[str, Any]:
    return await routing_table(op)


@app.get("/routing")
async def routing_table(op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    """路由表：供 APISIX 路由插件周期拉取并缓存；心跳超时的节点自动剔除。"""
    now = time.time()
    groups: dict[str, list[str]] = {}
    async with SessionLocal() as session:
        cutoff = datetime.now(UTC) - timedelta(seconds=HEARTBEAT_TIMEOUT_S)
        for node in (
            await session.execute(select(Node).where(Node.last_seen >= cutoff, Node.ready.is_(True)).order_by(Node.node_id))
        ).scalars():
            for label in node.labels:
                groups.setdefault(label, []).append(node.node_id)
        bindings = {
            binding.agent_id: binding.weights
            for binding in (await session.execute(select(NodeBinding).where(NodeBinding.tenant_id == op.tenant))).scalars()
        }
    return {"tenant_id": op.tenant, "groups": groups, "bindings": bindings, "default_group": "general", "generated_at": now}


# ---- Skill 商店（S9）----
class SkillRef(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")
    version: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class SkillPushIn(BaseModel):
    """推送已上架 Skill 到节点：显式节点列表，或按节点组标签选健康节点（都不给则全部健康节点）。"""

    skills: list[SkillRef] = Field(min_length=1, max_length=50)
    nodes: list[str] = Field(default_factory=list, max_length=500)
    label: str | None = None


@app.post("/skills/push", status_code=202)
async def push_skills(body: SkillPushIn, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    """为目标节点生成 reload_skills 指令（节点拉取后下载 → 验签 → 原子物化 → 回执）。"""
    async with SessionLocal() as session:
        cutoff = datetime.now(UTC) - timedelta(seconds=HEARTBEAT_TIMEOUT_S)
        nodes = (await session.execute(select(Node).where(Node.last_seen >= cutoff, Node.ready.is_(True)))).scalars()
        targets = list(dict.fromkeys(body.nodes)) or [node.node_id for node in nodes if body.label is None or body.label in node.labels]
    if not targets:
        raise HTTPException(409, "no target nodes (none registered / healthy for the given label)")
    cmd_in = CommandIn(type="reload_skills", args={"skills": [r.model_dump() for r in body.skills]})
    async with SessionLocal() as s:
        cmds = [await _enqueue(s, op, node_id, cmd_in) for node_id in sorted(targets)]
        _audit(s, op, "skill.push", ",".join(f"{r.name}@{r.version}" for r in body.skills)[:128], {"nodes": sorted(targets)})
        await s.commit()
    return {"commands": [{"node_id": c.node_id, "id": c.command_id} for c in cmds]}


class SkillEvalIn(BaseModel):
    """评测回放：cases 为空时取包内 evals/cases.jsonl。"""

    cases: list[dict[str, Any]] | None = Field(default=None, max_length=500)


@app.post("/skills/{name}/versions/{version}/eval")
async def eval_skill(name: str, version: str, body: SkillEvalIn, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    """编排一次 Skill 评测回放（见 console_api.skill_eval），结果经网关回写。"""
    try:
        summary = await skill_eval.run(name, version, tenant=op.tenant, cases=body.cases)
    except skill_eval.SkillEvalError as e:
        raise HTTPException(e.status, str(e)) from e
    async with SessionLocal() as s:
        detail = {k: summary[k] for k in ("run_ref", "pass_rate", "total", "threshold", "gate_passed")}
        _audit(s, op, "skill.eval", f"{name}@{version}", detail)
        await s.commit()
    return summary


def _user_token(authorization: str | None, x_ai_user_token: str | None) -> str | None:
    if x_ai_user_token:
        return x_ai_user_token
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip() or None
    return None


async def _gateway_proxy(
    method: str,
    path: str,
    op: Operator,
    token: str | None,
    *,
    json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    audit: tuple[str, str] | None = None,
    admin: bool = False,
) -> Any:
    """转发到能力网关（用户令牌放 X-AI-User-Token / 开发态 Bearer），网关错误状态码与 detail 原样返回。"""
    try:
        r = await gateway_client.request(method, path, user_token=token, json=json, params=params, admin=admin)
    except gateway_client.GatewayError as e:
        raise HTTPException(502, str(e)) from e
    try:
        data = r.json() if r.content else {}
    except ValueError:
        data = {"detail": r.text[:300]}
    if audit is not None:
        async with SessionLocal() as s:
            _audit(s, op, audit[0], audit[1], {"status": r.status_code} | (json or {}))
            await s.commit()
    if r.status_code >= 400:
        detail = data.get("detail") if isinstance(data, dict) else None
        raise HTTPException(r.status_code, str(detail or f"gateway returned HTTP {r.status_code}"))
    return data


@app.get("/skills")
async def list_skills(
    status: str | None = None,
    name: str | None = None,
    op: Operator = Depends(require(Role.USER)),
    authorization: str | None = Header(default=None),
    x_ai_user_token: str | None = Header(default=None),
) -> Any:
    """Skill 版本列表（审核页；转发网关 ``GET /skills?status=&name=``）。"""
    params = {k: v for k, v in (("status", status), ("name", name)) if v}
    return await _gateway_proxy("GET", "/skills", op, _user_token(authorization, x_ai_user_token), params=params)


@app.get("/skills/{name}/versions/{version}")
async def get_skill_version(
    name: str,
    version: str,
    op: Operator = Depends(require(Role.USER)),
    authorization: str | None = Header(default=None),
    x_ai_user_token: str | None = Header(default=None),
) -> Any:
    """Skill 版本详情（清单、扫描报告、评测结果；转发网关）。"""
    return await _gateway_proxy("GET", f"/skills/{name}/versions/{version}", op, _user_token(authorization, x_ai_user_token))


@app.post("/skills/{name}/versions/{version}/approve")
async def approve_skill(
    name: str,
    version: str,
    op: Operator = Depends(require(Role.USER)),
    authorization: str | None = Header(default=None),
    x_ai_user_token: str | None = Header(default=None),
) -> Any:
    """审批代理：携带审批人用户令牌转发到能力网关（Cedar approve_skill + 禁自批在网关判定），网关状态码原样返回。"""
    token = _user_token(authorization, x_ai_user_token)
    if not token:
        raise HTTPException(401, "approver user token required", headers={"WWW-Authenticate": "Bearer"})
    path = f"/skills/{name}/versions/{version}/approve"
    return await _gateway_proxy("POST", path, op, token, audit=("skill.approve", f"{name}@{version}"))


class RevokeIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


@app.post("/skills/{name}/versions/{version}/revoke")
async def revoke_skill(
    name: str,
    version: str,
    body: RevokeIn,
    op: Operator = Depends(require(Role.TENANT_ADMIN)),
    authorization: str | None = Header(default=None),
    x_ai_user_token: str | None = Header(default=None),
) -> Any:
    """吊销代理：转发网关 ``POST /skills/{n}/versions/{v}/revoke``（网关要求管理令牌：Console 以 CONSOLE_GATEWAY_ADMIN_TOKEN
    代为携带，操作者须为租户管理员）；节点随心跳拉取吊销列表生效。"""
    token = _user_token(authorization, x_ai_user_token)
    if not token:
        raise HTTPException(401, "user token required", headers={"WWW-Authenticate": "Bearer"})
    path = f"/skills/{name}/versions/{version}/revoke"
    info = await _gateway_proxy("GET", f"/skills/{name}/versions/{version}", op, token)
    if not isinstance(info, dict) or info.get("tenant") != op.tenant:
        raise HTTPException(404, "unknown skill version")
    audit = ("skill.revoke", f"{name}@{version}")
    return await _gateway_proxy("POST", path, op, token, json=body.model_dump(), audit=audit, admin=True)


def _visible_audit(op: Operator) -> Any:
    if op.role >= Role.TENANT_ADMIN:
        return Audit.tenant_id == op.tenant
    resource = Audit.detail["_resource"]
    assignment = exists(
        select(UserAgent.id).where(
            UserAgent.tenant_id == op.tenant,
            UserAgent.user == op.user,
            resource["agent_id"].as_string() == UserAgent.agent_id,
        )
    )
    # Legacy unstructured rows can contain ambiguous '@' display IDs. Only a
    # tenant administrator may read them; do not guess or silently backfill.
    return (
        (Audit.tenant_id == op.tenant)
        & (resource["protocol"].as_string() == "console-audit-resource-v1")
        & (resource["kind"].as_string() == "agent")
        & assignment
    )


@app.get("/audit")
async def audit(limit: int = 100, op: Operator = Depends(require(Role.ADMIN))) -> list[dict[str, Any]]:
    """查询本租户最近的审计记录（按时间正序，最新一条在最后）。"""
    async with SessionLocal() as s:
        q = select(Audit).where(_visible_audit(op)).order_by(Audit.id.desc()).limit(max(1, min(limit, 1000)))
        rows = list((await s.execute(q)).scalars())
    return [
        {"ts": a.ts.isoformat(), "actor": a.actor, "tenant": a.tenant_id, "action": a.action, "object": a.object, "detail": a.detail}
        for a in reversed(rows)
    ]


@app.get("/audit/search")
async def search_audit(
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    before_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
    actor: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    action: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
    object: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
    op: Operator = Depends(require(Role.ADMIN)),
) -> dict[str, Any]:
    if any(stamp is not None and stamp.tzinfo is None for stamp in (since, until)):
        raise HTTPException(422, "audit timestamps require an explicit timezone")
    if since is not None and until is not None and since > until:
        raise HTTPException(422, "since must not be after until")
    query = select(Audit).where(_visible_audit(op))
    if before_id is not None:
        query = query.where(Audit.id < before_id)
    for column, value in ((Audit.actor, actor), (Audit.action, action), (Audit.object, object)):
        if value is not None:
            query = query.where(column == value)
    if since is not None:
        query = query.where(Audit.ts >= since)
    if until is not None:
        query = query.where(Audit.ts <= until)
    async with SessionLocal() as session:
        rows = list((await session.execute(query.order_by(Audit.id.desc()).limit(limit + 1))).scalars())
    return {
        "items": [
            {
                "id": row.id,
                "ts": row.ts.isoformat(),
                "actor": row.actor,
                "tenant": row.tenant_id,
                "action": row.action,
                "object": row.object,
                "detail": row.detail,
            }
            for row in rows[:limit]
        ],
        "next_before_id": rows[limit - 1].id if len(rows) > limit else None,
        "order": "newest_first",
    }


@app.get("/metrics/operations")
async def operation_metrics(op: Operator = Depends(require(Role.TENANT_ADMIN))) -> dict[str, Any]:
    async with SessionLocal() as session:
        agents = await session.scalar(select(func.count(Agent.id)).where(Agent.tenant_id == op.tenant))
        versions: dict[str, int] = {
            status: count
            for status, count in (
                await session.execute(
                    select(AgentVersion.status, func.count(AgentVersion.id))
                    .where(
                        AgentVersion.tenant_id == op.tenant,
                    )
                    .group_by(AgentVersion.status)
                )
            ).all()
        }
        assignments = await session.scalar(select(func.count(UserAgent.id)).where(UserAgent.tenant_id == op.tenant))
        principals = await session.scalar(select(func.count(func.distinct(UserAgent.user))).where(UserAgent.tenant_id == op.tenant))
        bindings = await session.scalar(select(func.count(NodeBinding.id)).where(NodeBinding.tenant_id == op.tenant))
        commands: dict[str, int] = {
            status: count
            for status, count in (
                await session.execute(
                    select(NodeCommand.status, func.count(NodeCommand.id))
                    .where(
                        NodeCommand.tenant_id == op.tenant,
                    )
                    .group_by(NodeCommand.status)
                )
            ).all()
        }
        audits = await session.scalar(select(func.count(Audit.id)).where(Audit.tenant_id == op.tenant))
        prereleases = await session.scalar(
            select(func.count(AgentVersion.id)).where(
                AgentVersion.tenant_id == op.tenant,
                AgentVersion.status == "published",
                AgentVersion.canary_percent == 0,
            )
        )
    return {
        "tenant_id": op.tenant,
        "scope": "console_control_plane",
        "generated_at": datetime.now(UTC).isoformat(),
        "agents": agents,
        "versions": versions,
        "pre_release_versions": prereleases,
        "assignment_relations": assignments,
        "assigned_principals": principals,
        "agent_binding_records": bindings,
        "commands": commands,
        "audit_events": audits,
        "runtime_execution": {"available": False, "reason": "not_collected_by_console"},
    }


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """健康检查。"""
    return {"status": "ok"}


class OfflineIn(BaseModel):
    request_id: str = Field(min_length=8, max_length=96)
    expected_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


@app.post("/agents/{agent_id}/versions/{version}/offline")
async def offline(agent_id: str, version: str, body: OfflineIn, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    async with SessionLocal() as session:
        await assert_assigned(session, op, agent_id)
        await lifecycle_batches.assert_mutation_allowed(session, op, agent_id, version)
        row = await _version(session, op, agent_id, version, lock=True)
        if body.expected_digest is not None and _config_digest(row) != body.expected_digest:
            raise HTTPException(409, "frozen configuration changed")
        if row.status not in {"published", "offline"}:
            raise HTTPException(409, "only published versions may be taken offline")
        before = _audit_summary(row)
        result = await _sync("POST", f"/admin/agents/{agent_id}/versions/{version}/offline", op, {"request_id": body.request_id})
        row.status = "offline"
        _audit(
            session,
            op,
            "agent.offline",
            f"{agent_id}@{version}",
            {"before": before, "after": _audit_summary(row), "request_id": body.request_id, "inflight": "unchanged"},
            agent_id=agent_id,
        )
        await session.commit()
        return result


@app.get("/agents/{agent_id}/visibility")
async def get_visibility(agent_id: str, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    async with SessionLocal() as session:
        await assert_assigned(session, op, agent_id)
        agent = await session.scalar(select(Agent).where(Agent.tenant_id == op.tenant, Agent.agent_id == agent_id))
        if agent is None:
            raise HTTPException(404)
        row = await session.scalar(select(Visibility).where(Visibility.tenant_id == op.tenant, Visibility.agent_id == agent_id))
        return {
            "agent_id": agent_id,
            "groups": row.groups if row else [],
            "roles": row.roles if row else [],
            "allowlist": row.allowlist if row else [],
            "runtime_sync_enabled": os.environ.get("CONSOLE_VISIBILITY_RUNTIME_SYNC") == "1",
        }


@app.get("/audit/{audit_id}")
async def audit_detail(audit_id: int, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    async with SessionLocal() as session:
        row = await session.scalar(select(Audit).where(Audit.id == audit_id, _visible_audit(op)))
        if row is None:
            raise HTTPException(404)
        return {
            "id": row.id,
            "ts": row.ts.isoformat(),
            "actor": row.actor,
            "tenant": row.tenant_id,
            "action": row.action,
            "object": row.object,
            "detail": row.detail,
        }


async def lifecycle_execute(
    action: str, agent_id: str, version: str, parameters: dict[str, Any], op: Operator, config_digest: str
) -> dict[str, Any]:
    if action == "publish":
        return await publish(agent_id, version, PublishIn(**parameters, expected_digest=config_digest), op)
    if action == "offline":
        return await offline(agent_id, version, OfflineIn(**parameters, expected_digest=config_digest), op)
    if action == "assign_admins":
        return await replace_agent_admins(agent_id, AgentAdminsIn(**parameters), op)
    if action == "set_visibility":
        return await set_visibility(agent_id, VisibilityIn(**parameters), op)
    raise HTTPException(422, "unknown lifecycle action")


async def lifecycle_observe(
    action: str, agent_id: str, version: str, parameters: dict[str, Any], op: Operator, config_digest: str
) -> dict[str, Any]:
    # Current state can be observed, but is never presented as causal proof or a new write receipt.
    async with SessionLocal() as session:
        await assert_assigned(session, op, agent_id)
        row = await _version(session, op, agent_id, version)
        if action in {"publish", "offline"}:
            target = "published" if action == "publish" else "offline"
            return {
                "observed": row.status == target and _config_digest(row) == config_digest,
                "evidence": {"source": "console_current_state", "status": row.status, "causal_commit_proof": False},
            }
        if action == "assign_admins":
            current = list(
                (
                    await session.scalars(select(UserAgent.user).where(UserAgent.tenant_id == op.tenant, UserAgent.agent_id == agent_id))
                ).all()
            )
            return {
                "observed": sorted(current) == sorted(set(parameters["users"])),
                "evidence": {"source": "console_current_assignments", "causal_commit_proof": False},
            }
        if action == "set_visibility":
            current = await session.scalar(select(Visibility).where(Visibility.tenant_id == op.tenant, Visibility.agent_id == agent_id))
            same = current is not None and all(
                sorted(set(getattr(current, k))) == sorted(set(parameters[k])) for k in ["groups", "roles", "allowlist"]
            )
            return {"observed": same, "evidence": {"source": "console_current_visibility", "causal_commit_proof": False}}
    return {"observed": False, "evidence": {"reason": "not_observed"}}


lifecycle_batches.configure_callbacks(execute=lifecycle_execute, observe=lifecycle_observe)


@app.get("/lifecycle-batches")
async def my_lifecycle_batches(op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    lifecycle_batches._guard()
    async with SessionLocal() as session:
        rows = (
            await session.scalars(
                select(lifecycle_batches.LifecycleBatch)
                .where(lifecycle_batches.LifecycleBatch.tenant_id == op.tenant, lifecycle_batches.LifecycleBatch.actor == op.user)
                .order_by(lifecycle_batches.LifecycleBatch.created_at.desc())
                .limit(20)
            )
        ).all()
        visible = []
        for row in rows:
            try:
                current = await lifecycle_batches._batch(session, row.batch_id, op)
            except HTTPException as exc:
                if exc.status_code not in {403, 404}:
                    raise
                continue
            visible.append(lifecycle_batches._view(current))
        return {"items": visible, "limit": 20, "complete": False}

# Signed read-only human-confirmation observation for the explicit child Run.
app.include_router(builder_confirmation_bridge_v1.router)

app.include_router(builder_semantic_runtime_v5.router)
app.include_router(builder_evaluation_principal_v1.router)
