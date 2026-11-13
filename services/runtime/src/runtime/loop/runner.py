"""Run driver: creates the Run, assembles context, drives the harness turn loop, routes tool calls
through the gate, executes tools, appends every step to the event log and yields unified events.

Resume (checkpoint via replay): a Run whose log holds a TOOL_REQUESTED without a TOOL_RESULT is
continued by first completing that call (if approved), then handing the tool result back to the
harness — the harness is never asked to re-decide an already recorded call.

（Run 驱动器：创建 Run、组装上下文、驱动 harness 的模型轮次循环、把工具调用交给闸口判定、
执行工具、把每一步都追加写入事件日志，并把统一事件流 yield 给上层调用方（API 层）。

续跑（通过重放实现 checkpoint）：若某个 Run 的事件日志里存在一条 TOOL_REQUESTED 但还没有
对应的 TOOL_RESULT，说明上次执行在该工具调用处被挂起（如等待审批）；续跑时先补完这个挂起
调用（若已批准），再把工具结果交还给 harness 继续——harness 永远不会被要求对一个已经记录在
案的调用重新做决策，这保证了幂等与可重放性。）

本模块自身不执行任何工具：所有工具副作用统一经由 loop.toolbroker.handle_tool 产生。

持久化执行（S7）：Worker 持租约（fence_scope）调用 ``drive_durable(run_id)``——从 t_run / t_run_input / t_run_credential
加载版本快照、初始消息与发起人凭据，按事件日志重放续跑（即 drive）。预算（DEF-1）：Agent 配置
``budget{max_total_tokens, max_wall_s}`` 为主控（从事件日志累计，接管不重置；墙钟自首次进入 working 起算，排队与挂起等人的
时间不计），轮数上限降为兜底。
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_contract import (
    CardEvent,
    CardType,
    DoneEvent,
    ErrorEvent,
    Event,
    HookPoint,
    InputRequiredEvent,
    RunEvent,
    RunEventType,
    RunState,
    SessionHandle,
    SessionSpec,
    TextEvent,
    ThinkingEvent,
    ThinkingVisibility,
    ToolResultEvent,
    ToolSpec,
    ToolUseEvent,
    TurnInput,
    UsageEvent,
)
from ai_contract.data_class import Level
from runtime import credentials, model_versions, output_schema, resource_context
from runtime.api.resource_mounts import ResourceMountError
from runtime.assemble.assembler import assemble
from runtime.config import settings
from runtime.context import compact, metering
from runtime.guard.gate import GateContext, principal_attrs
from runtime.guard.hooks import HookChain, HookConfigError, HookOutcome
from runtime.harness import registry
from runtime.loop import active, discovery, user_input
from runtime.loop import data_class as dc
from runtime.loop.toolbroker import (
    BatchItem,
    RunCtx,
    handle_batch,
    handle_tool,
    hmac_json,
    operation_view,
    record_unknown_result,
    taint_of,
)
from runtime.observe import tracing
from runtime.rag import execution as rag_execution
from runtime.rag.retrieval import RagError
from runtime.run import invariant
from runtime.skills.verify import SkillVerifyError
from runtime.state.db import AgentVersion, DebugAttempt, Run, RunEventRow, RunInput, SessionLocal
from runtime.state.eventlog import EventLog, LeaseLost, RunNotFound, StaleWriter, claim_new_run, current_fence
from runtime.worker.settings import worker_settings

logger = logging.getLogger(__name__)

FIRST_LEASE_EPOCH = 1  # 新 Run 的首个租约纪元（create_run(lease_owner=...) 同事务置租时即为它）
MAX_TOOL_ROUNDS = 8  # 单次 drive 调用内允许的最大模型-工具往返轮数，超出则判为失败，避免死循环
BUDGET_MAX_ROUNDS = 64  # 配置了 budget（DEF-1）时轮数上限降为兜底，可用 budget.max_rounds 覆盖
SUSPENDED_STATES = (RunState.INPUT_REQUIRED.value, RunState.AUTH_REQUIRED.value)  # 等人工的状态：不计入墙钟预算
# 只允许平台产出的事件类型：harness 若产出这些事件，runner 丢弃并记 HARNESS_FORGED_PLATFORM_EVENT。
PLATFORM_ONLY_EVENTS = (ToolResultEvent, CardEvent, InputRequiredEvent)
# harness 进程池已满（ai_harness_stdio.PoolExhausted.code，S6 §3）：可重试的错误码。按 code 属性识别，不导入可选依赖。
POOL_EXHAUSTED = "POOL_EXHAUSTED"
# 开会话时实际 harness 版本与发布快照 harness_version 不一致（S6 评审）：失败关闭，不用另一版本的 harness 跑该快照。
HARNESS_VERSION_MISMATCH = "HARNESS_VERSION_MISMATCH"


def _harness_version_mismatch(harness: Any, session: SessionHandle, agent: AgentVersion) -> str | None:
    """harness 持有循环的适配器（goose / dsh，经 ACP 桥）：该会话 opened 帧回报的版本须等于快照冻结的 harness_version。
    适配器提供 session_capabilities(session)（StdioHarness）且快照有版本时才核对；其他适配器不受影响。"""
    probe = getattr(harness, "session_capabilities", None)
    caps = probe(session) if agent.harness_version and callable(probe) else None
    if caps is None or caps.loop_owner != "harness" or caps.version == agent.harness_version:
        return None
    return f"harness '{caps.name}' version {caps.version!r} differs from the published snapshot {agent.harness_version!r}"


def parallel_enabled(agent: AgentVersion, harness: Any) -> bool:
    """并行工具调用（S9，D149）：Agent 版本快照 parallel_tool_calls 为 true 且适配器声明支持时才按批处理；默认关。"""
    return (agent.config or {}).get("parallel_tool_calls") is True and bool(harness.capabilities().parallel_tool_calls)


def request_extra(level: Level, alias: str) -> dict[str, Any]:
    """按 Run 数据等级给模型请求附加的字段（OPT-4，D152）：回退通道不准许时 disable_fallbacks（LiteLLM 1.107 按请求关闭回退），
    等级 ≥ internal 时网关回调只记元数据（metadata.mask_input / mask_output）。public 且准许回退时为空（请求体不变）。"""
    extra: dict[str, Any] = {}
    if not dc.fallbacks_allowed(alias, level, settings):
        extra["disable_fallbacks"] = True
    if level >= Level.INTERNAL:
        extra["metadata"] = {"data_class": level.value, "mask_input": True, "mask_output": True}
    return extra


def _configure_session(harness: Any, session: SessionHandle, parallel: bool, extra: dict[str, Any]) -> None:
    """把并行开关与按等级附加的请求字段下发给提供 configure_session 的适配器（litellm；不属于 Contract，其他适配器忽略）。"""
    configure = getattr(harness, "configure_session", None)
    if callable(configure):
        configure(session, parallel_tool_calls=parallel, request_extra=extra)


def _reconcile_card(unknown: list[dict[str, Any]], operations: dict[str, dict[str, Any] | None]) -> dict[str, Any]:
    """对账卡 payload：首要字段为日志中最后一个结果未知的调用（与单个调用时一致）；多个（并行批次）时另附 calls[] 列出全部。"""
    last = unknown[-1]
    op = operations.get(str(last.get("operation_id")))
    payload = dict(last) | ({"operation": op} if op else {})
    if len(unknown) > 1:
        payload["calls"] = [
            dict(u) | ({"operation": operations[str(u.get("operation_id"))]} if operations.get(str(u.get("operation_id"))) else {})
            for u in unknown
        ]
    return payload


def thinking_visibility(agent: AgentVersion) -> ThinkingVisibility:
    """读取 Agent 版本配置中的 thinking_visibility；缺省或取值非法时按 internal 处理（失败关闭）。"""
    value = (agent.config or {}).get("thinking_visibility", "internal")
    return value if value in ("internal", "summary", "full") else "internal"


@dataclass(frozen=True)
class Budget:
    """DEF-1 双预算：令牌（输入 + 输出，与 S5 token_budget 同口径）与墙钟（秒，扣除挂起等人的区间），至少配置其一。"""

    max_total_tokens: int | None = None
    max_wall_s: float | None = None
    max_rounds: int = BUDGET_MAX_ROUNDS


def budget_of(agent: AgentVersion) -> Budget | None:
    """读取 Agent 版本配置中的 budget；未配置返回 None（行为与此前一致）。不合规抛 ValueError（运行期失败关闭）。"""
    raw = (agent.config or {}).get("budget")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("budget must be an object")
    unknown = sorted(set(raw) - {"max_total_tokens", "max_wall_s", "max_rounds"})
    if unknown:
        raise ValueError(f"budget has unknown keys {unknown}")

    def positive(key: str, kinds: tuple[type, ...]) -> Any:
        v: Any = raw.get(key)
        if v is not None and (isinstance(v, bool) or not isinstance(v, kinds) or not isinstance(v, int | float) or v <= 0):
            raise ValueError(f"budget.{key} must be a positive number")
        return v

    tokens, wall, rounds = positive("max_total_tokens", (int,)), positive("max_wall_s", (int, float)), positive("max_rounds", (int,))
    if tokens is None and wall is None:
        raise ValueError("budget needs max_total_tokens or max_wall_s")
    return Budget(tokens, float(wall) if wall is not None else None, rounds or BUDGET_MAX_ROUNDS)


def usage_tokens(prior: list[RunEvent]) -> dict[str, int]:
    """从事件日志累计本 Run 的模型用量（各 MODEL_RESPONSE 的 input / output tokens；与 S5 token_budget 同口径）。"""
    usage = {"input_tokens": 0, "output_tokens": 0}
    for e in prior:
        if e.type == RunEventType.MODEL_RESPONSE:
            u = e.payload.get("usage") or {}
            usage["input_tokens"] += int(u.get("input_tokens") or 0)
            usage["output_tokens"] += int(u.get("output_tokens") or 0)
    return usage | {"total_tokens": usage["input_tokens"] + usage["output_tokens"]}


def wall_seconds(prior: list[RunEvent], now: datetime | None = None) -> float:
    """本 Run 已耗墙钟秒数：自首次迁入 working 起算（创建后在队列里等待的时间不计），扣除 state_changed 记录的挂起等人区间
    （input-required / auth-required）。全部取自事件日志，接管不重置；尚未进入过 working 时为 0。"""
    now = now or datetime.now(UTC)
    created = next(
        (e.ts for e in prior if e.type == RunEventType.RUN_STATE_CHANGED and e.payload.get("to") == RunState.WORKING.value), None
    )
    if created is None:
        return 0.0
    paused, since = 0.0, None
    for e in prior:
        if e.type != RunEventType.RUN_STATE_CHANGED:
            continue
        suspended = e.payload.get("to") in SUSPENDED_STATES
        if suspended and since is None:
            since = e.ts
        elif not suspended and since is not None:
            paused += (e.ts - since).total_seconds()
            since = None
    if since is not None:
        paused += (now - since).total_seconds()
    return max(0.0, float((now - created).total_seconds()) - paused)


def budget_exceeded(budget: Budget, prior: list[RunEvent], now: datetime | None = None) -> dict[str, Any] | None:
    """超预算时返回 RUN_ERROR 附加字段（budget / used / limit），否则 None。"""
    if budget.max_total_tokens is not None:
        used = usage_tokens(prior)["total_tokens"]
        if used >= budget.max_total_tokens:
            return {"budget": "tokens", "used": used, "limit": budget.max_total_tokens}
    if budget.max_wall_s is not None:
        wall = wall_seconds(prior, now)
        if wall >= budget.max_wall_s:
            return {"budget": "wall", "used": round(wall, 3), "limit": budget.max_wall_s}
    return None


async def create_run(
    agent: AgentVersion,
    subject: str,
    session_id: str | None,
    actor: str | None = None,
    rollout: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    initial_messages: list[dict[str, Any]] | None = None,
    *,
    durable: bool = False,
    credential: str | None = None,
    lease_owner: str | None = None,
) -> str:
    """创建一个新 Run：写入 t_run 行并追加 RUN_CREATED 事件（seq=1），返回新生成的 run_id。
    actor 为代为执行的 Agent / 应用（来自令牌的 act 声明或签发客户端），rollout 为选版原因（灰度），均随 RUN_CREATED 进事件日志。

    attachments 为本 Run 附件的元信息 `[{"artifact_id", "source_run_id", "data_class"}]`（D88）：原样写入 RUN_CREATED 的
    `attachments`，并据此写 `inherited_taint`——任一附件为 confidential（或分级缺失 / 无法识别，失败关闭）即 "confidential"，
    否则 None；该污点在本 Run 首次驱动与之后每次续跑时由 `_replayed_taint` 读取。默认 None 时不写这两个键（日志不变）。

    initial_messages 为首次驱动将使用的初始消息（含附件说明消息）：其指纹写入 RUN_CREATED 的 `initial_messages_hash`，
    把初始消息与事件日志绑定——续跑回传的初始消息必须与之一致（API 层 409，drive 兜底 INVARIANT_VIOLATION）。
    默认 None 时不写该键。

    durable（S7，D108 / D109）：持久化执行的 Run——t_run.durable=1，同一事务写 t_run_input（initial_messages，须给出）与
    发起人凭据 credential（非空时，AES-GCM 加密存 t_run_credential），使其可由 Worker 接管续跑。

    lease_owner（/v1/messages 内联执行）：同一事务内以该持有者直接置租约（纪元 FIRST_LEASE_EPOCH、有效期 LEASE_TTL_S），
    提交后调用方以 ``lease.hold(run_id, lease_owner, epoch=FIRST_LEASE_EPOCH)`` 接管心跳——reaper / Worker 看不到无租约窗口。"""
    async with SessionLocal() as s:
        run_id = await persist_run(
            s,
            agent,
            subject,
            session_id,
            actor,
            rollout,
            attachments,
            initial_messages,
            durable=durable,
            credential=credential,
            lease_owner=lease_owner,
        )
        await s.commit()
    return run_id


async def persist_run(
    s: AsyncSession,
    agent: AgentVersion,
    subject: str,
    session_id: str | None,
    actor: str | None = None,
    rollout: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    initial_messages: list[dict[str, Any]] | None = None,
    *,
    durable: bool = False,
    credential: str | None = None,
    lease_owner: str | None = None,
    run_id: str | None = None,
    attempt_id: str | None = None,
    value_hmac: str | None = None,
    snapshot_hash: str | None = None,
) -> str:
    if durable and initial_messages is None:
        raise ValueError("durable runs need initial_messages")
    run_id = run_id or "run_" + uuid.uuid4().hex[:20]
    # Same transaction as Run, inputs, credentials and workbench binding.
    from runtime.execution.concurrency import admit_run
    from runtime.execution.concurrency import config_of as concurrency_config

    await admit_run(s, agent, run_id)
    created: dict[str, Any] = {
        "agent_id": agent.agent_id,
        "agent_version": agent.version,
        "model_alias": agent.model_alias,
        "subject": subject,
        "actor": actor,
        "rollout": rollout,
    }
    from runtime.quality.common import source_binding

    created["quality_source"] = source_binding(agent)
    if "quality_governed" in (agent.config or {}):
        created["governed_quality"] = True
    if concurrency_config(agent.config) is not None:
        created["execution_limits"] = {"max_concurrent_runs": concurrency_config(agent.config)}
    if attachments is not None:
        created["attachments"] = attachments
        created["inherited_taint"] = "confidential" if any(a.get("data_class") not in ("public", "internal") for a in attachments) else None
    if initial_messages is not None:
        created[invariant.INITIAL_MESSAGES_HASH] = invariant.message_hash(initial_messages)
    if attempt_id is not None:
        if value_hmac is None or snapshot_hash is None:
            raise ValueError("workbench create requires content and snapshot bindings")
        created.update(workbench_attempt_id=attempt_id, workbench_value_hmac=value_hmac, workbench_snapshot_hash=snapshot_hash)
    s.add(
        Run(
            run_id=run_id,
            tenant_id=agent.tenant_id,
            agent_id=agent.agent_id,
            agent_version=agent.version,
            model_alias=agent.model_alias,
            subject=subject,
            session_id=session_id,
            durable=durable,
        )
    )
    await s.flush()
    await EventLog(s).append(run_id, RunEventType.RUN_CREATED, created)
    if durable:
        assert initial_messages is not None
        s.add(RunInput(run_id=run_id, messages=initial_messages, fingerprint=invariant.message_hash(initial_messages)))
        if credential:
            await credentials.store_credential(s, run_id, subject, credential)
    if lease_owner is not None:
        epoch = await claim_new_run(s, run_id, lease_owner, worker_settings.lease_ttl_s)
        assert epoch == FIRST_LEASE_EPOCH, epoch
    return run_id


async def drive(
    run_id: str,
    agent: AgentVersion,
    subject: str,
    messages: list[dict[str, Any]],
    credential: str | None = None,
    credential_subject: str | None = None,
    credential_expires_at: datetime | None = None,
) -> AsyncIterator[Event]:
    """驱动一个 Run 的执行（首次执行或续跑均走此函数）：
    1) 组装上下文与工具集，构造 SessionSpec；
    2) 读取事件日志判断是应该 open_session 还是 resume（重放）；若存在未完成的挂起调用，先补完；
    3) 进入模型-工具往返循环，每轮先做不变量校验，再驱动一次 harness 轮次，按事件类型分流处理；
    4) 模型不再请求工具即视为完成；工具调用则交给 toolbroker.handle_tool 处理，挂起则提前返回；
    5) 超过 MAX_TOOL_ROUNDS 轮未结束则判为失败。

    观测：每次 drive 调用生成一条 OTel Trace（根 span `run {agent_id}`，退出时无论正常/异常都结束）。
    续跑策略：续跑**新建** Trace，并在根 span 属性 `ai.resumed_from_trace_id` 记录上一条 Trace；
    同一 Run 的各条 Trace 以 `langfuse.session.id=run_id` 归入 Langfuse 同一 Session。t_run.trace_id
    始终指向最近一次 drive 的 Trace，与本次下发的 DoneEvent.trace_id 一致。
    本包装层只给 DoneEvent 补 trace_id 并记录停止原因，事件的种类、顺序与消费语义与 _drive 完全一致。

    credential_subject 为 credential（执行工具所用令牌）所属主体（D87）。非 None 且与 Run 发起主体（subject）不同时，
    记入 TOOL_EXECUTING 事件与工具审计；默认 None 时行为与此前完全一致。D87 修订后续跑只允许发起人，经 API 传入的
    credential_subject 恒等于发起主体，因此不会写入；机制保留。

    credential_expires_at（S7）：令牌到期时间，非 None 时工具代理在每次 TOOL_EXECUTING 前检查剩余有效期。
    本次 drive 结束时 Run 已进入终态则删除其存储凭据（t_run_credential，D113）。
    """
    try:
        with tracing.run_span(run_id, agent, subject, agent.model_alias) as rs:
            try:
                model_plan = await model_versions.verify_execution(agent, cfg=settings)
            except model_versions.ModelVersionError as exc:
                await _fail(run_id, exc.code, str(exc), "model version")
                yield ErrorEvent(code=exc.code, message=str(exc))
                yield DoneEvent(run_id=run_id, stop_reason="error", trace_id=rs.trace_id)
                return
            driving = _drive(run_id, agent, subject, messages, rs, credential, credential_subject, credential_expires_at)
            try:
                while True:
                    try:
                        # Do not retain a ContextVar token across a yield to the consumer:
                        # consumers may resume/close this generator in another task.
                        with model_versions.execution_scope(model_plan):
                            ev = await anext(driving)
                    except StopAsyncIteration:
                        break
                    if isinstance(ev, DoneEvent):
                        ev = ev.model_copy(update={"trace_id": rs.trace_id})
                        tracing.record_stop(rs.span, ev.stop_reason)
                    yield ev
            finally:
                with model_versions.execution_scope(model_plan):
                    await driving.aclose()
    finally:
        # 无论正常结束、出错（含 StaleWriter）还是被关闭：Run 已是终态就删存储的凭据（如取消 API 抢先置了 canceled）
        await _forget_credential_if_terminal(run_id)


async def _forget_credential_if_terminal(run_id: str) -> None:
    """Run 已是终态（completed / failed / canceled）时删除其存储的发起人凭据（尽力而为：失败只记日志）。"""
    try:
        async with SessionLocal() as s:
            run = await s.get(Run, run_id)
            if run is None or not RunState(run.state).terminal:
                return
            await credentials.delete_credential(run_id, s)
            await s.commit()
    except Exception:
        logger.warning("could not delete stored credential of terminal run %s", run_id, exc_info=True)


async def drive_durable(run_id: str) -> AsyncIterator[Event]:
    """持久化执行入口（供 Worker；调用方已持租约并处于 fence_scope 内）：从 t_run 与 t_run_input 加载 Agent 版本快照、
    初始消息与发起人凭据，按事件日志重放续跑（即 drive，不另行实现）。

    - Run 已是终态：只清理凭据，不产出事件；处于 auth-required / input-required（等人工）：不驱动，不产出事件；
    - 快照或初始消息缺失：RUN_ERROR RUN_SNAPSHOT_MISSING，Run failed；
    - 凭据缺失（强制鉴权时）或剩余有效期 < CREDENTIAL_MIN_TTL_S：写 INPUT_REQUESTED{kind:credential}、CAS 迁 input-required，
      下发 InputRequiredEvent + done(awaiting) 后结束（发起人经 /input kind=credential 刷新后再入队）。
    Run 不存在抛 RunNotFound；租约失效时写入抛 LeaseLost（由调用方处理）。"""
    async with SessionLocal() as s:
        run = await s.get(Run, run_id)
        if run is None:
            raise RunNotFound(run_id)
        created = await s.get(RunEventRow, (run_id, 1))
        marker = created.payload.get("rollout") if created is not None else None
        private_attempt = await s.scalar(select(DebugAttempt.attempt_id).where(DebugAttempt.result["run_id"].as_string() == run_id))
        if (
            private_attempt is not None
            or (isinstance(marker, str) and marker.startswith(("isolated-draft:", "quality:")))
            or marker == "isolated-evaluation"
            or (isinstance(marker, str) and marker.startswith("managed-builder:"))
        ):
            # These one-shot executions own immutable snapshots and inline CAS
            # dispatch. A stray queue delivery must never load a formal version.
            return
        state = RunState(run.state)
        subject = run.subject
        agent = (
            (
                await s.execute(
                    select(AgentVersion).where(
                        AgentVersion.agent_id == run.agent_id,
                        AgentVersion.version == run.agent_version,
                        AgentVersion.tenant_id == run.tenant_id,
                    )
                )
            )
            .scalars()
            .first()
        )
        stored = await s.get(RunInput, run_id)
    if state.terminal:
        await credentials.delete_credential(run_id)
        return
    if state not in (RunState.SUBMITTED, RunState.WORKING):
        return
    if agent is None or stored is None:
        msg = f"run {run_id}: agent version snapshot or stored initial messages missing; cannot continue"
        await _fail(run_id, "RUN_SNAPSHOT_MISSING", msg, "snapshot missing")
        await credentials.delete_credential(run_id)  # 终态即删存储的发起人凭据（D113）
        yield ErrorEvent(code="RUN_SNAPSHOT_MISSING", message=msg)
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    cred = await credentials.load_credential(run_id)
    reason = None
    if cred is None:
        reason = "missing" if settings.auth_required else None
    elif not credentials.is_fresh(cred.expires_at):
        reason = "expiring"
    if reason is not None:
        async with SessionLocal() as s:
            log = EventLog(s)
            await log.transition(run_id, RunState.WORKING, "start")  # submitted 不能直接迁 input-required
            asked = await user_input.request_credential(log, run_id, None, reason)
            await s.commit()
        yield asked
        yield DoneEvent(run_id=run_id, stop_reason="awaiting")
        return
    driving = cast(
        AsyncGenerator[Event, None],
        drive(
            run_id,
            agent,
            subject,
            list(stored.messages),
            credential=cred.token if cred else None,
            credential_subject=cred.subject if cred else None,
            credential_expires_at=cred.expires_at if cred else None,
        ),
    )
    async with aclosing(driving) as events:
        async for ev in events:
            yield ev


async def _bind_trace(s: AsyncSession, run_id: str, rs: tracing.RunSpan) -> None:
    """在调用方事务内把本次 Trace 写入 t_run.trace_id；若此前已有不同的 trace_id（续跑），记到根 span 上。"""
    run = await s.get(Run, run_id)
    if run is None:
        return  # Run 不存在：交给随后的 EventLog 操作抛 RunNotFound
    if run.trace_id and run.trace_id != rs.trace_id:
        rs.span.set_attribute("ai.resumed_from_trace_id", run.trace_id)
    run.trace_id = rs.trace_id


async def _tool_requested_seq(run_id: str, call_id: str) -> int | None:
    """从事件日志查该调用 TOOL_REQUESTED 事件的 seq（工具 span 用于与事件日志对齐）。"""
    async with SessionLocal() as s:
        log = await EventLog(s).list(run_id)
    return next((e.seq for e in log if e.type == RunEventType.TOOL_REQUESTED and e.payload.get("call_id") == call_id), None)


async def _stop_if_canceled(run_id: str) -> bool:
    """在新会话里读取 Run 的当前状态：若已被取消 API 抢先置为 canceled（终态），追加 RUN_DONE(cancelled)
    并返回 True——调用方应停止循环、下发 done(cancelled) 后返回；终态不允许任何迁移，继续执行只会在
    下一次状态迁移时抛 ValueError。未被取消（或 Run 不存在，交给后续 EventLog 操作抛 RunNotFound）返回 False。"""
    async with SessionLocal() as s:
        run = await s.get(Run, run_id)
        if run is None or run.state != RunState.CANCELED:
            return False
        await EventLog(s).append(run_id, RunEventType.RUN_DONE, {"stop_reason": "cancelled"})
        await s.commit()
    return True


def _replayed_taint(prior: list[RunEvent], tools_by_name: dict[str, ToolSpec]) -> set[str]:
    """从事件日志重建本 Run 的数据分类污点（ADR-0010，D88/D89）：RUN_CREATED 的 inherited_taint（附件继承），
    加上每个 TOOL_RESULT 按 `taint_of(status, data_class)` 计出的污点（与工具代理实时传播同一口径：ok 与 error 都计）。
    数据分类优先取 TOOL_RESULT 自身记录的 data_class（含 post_tool hook 的升级）；旧事件没有该字段时，
    按其 TOOL_REQUESTED 的工具名回退到当前工具表。"""
    requested = {e.payload["call_id"]: e.payload.get("tool") for e in prior if e.type == RunEventType.TOOL_REQUESTED}
    taint: set[str] = set()
    for e in prior:
        if e.type == RunEventType.RUN_CREATED and e.payload.get("inherited_taint") == "confidential":
            taint.add("confidential")
        if e.type != RunEventType.TOOL_RESULT:
            continue
        data_class = e.payload.get("data_class")
        if data_class is None:
            tool = tools_by_name.get(requested.get(e.payload["call_id"]) or "")
            data_class = tool.data_class if tool else None
        taint |= taint_of(e.payload.get("status"), data_class)
    return taint


_TOOL_STATUSES = frozenset({"ok", "error", "denied", "pending_approval"})


def _tool_statuses(prior: list[RunEvent], history: list[dict[str, Any]]) -> dict[str, Any]:
    """TurnInput.tool_statuses（Contract V1.1）：本轮历史中各工具结果的处理状态，取自事件日志的 TOOL_RESULT。
    适配器据此把 denied / error 结果以错误形式交给模型（如 claude-sdk 的 tool_result.is_error）；无工具结果时为空。"""
    in_history = {m.get("call_id") for m in history if m.get("role") == "tool"}
    return {
        e.payload["call_id"]: e.payload["status"]
        for e in prior
        if e.type == RunEventType.TOOL_RESULT and e.payload.get("call_id") in in_history and e.payload.get("status") in _TOOL_STATUSES
    }


def _pre_model_payload(prior: list[RunEvent], agent: AgentVersion, messages_hash: str, rc: RunCtx) -> dict[str, Any]:
    """pre_model hook 的负载：轮次与累计用量都从事件日志计算（续跑前后一致），不含消息原文。"""
    return {
        "round": sum(1 for e in prior if e.type == RunEventType.MODEL_REQUEST) + 1,
        "model_alias": agent.model_alias,
        "n_messages": len(rc.history),
        "messages_hash": messages_hash,
        "taint": sorted(rc.gate.taint),
        "usage": usage_tokens(prior),
    }


async def _fail(run_id: str, code: str, message: str, reason: str, **extra: Any) -> None:
    """记一条 RUN_ERROR 并把 Run 迁移到 failed（hook 拒绝 / 配置不合规等平台侧失败）。"""
    async with SessionLocal() as s:
        log = EventLog(s)
        await log.append(run_id, RunEventType.RUN_ERROR, {"code": code, "message": message} | extra)
        await log.transition(run_id, RunState.FAILED, reason)
        await s.commit()


async def _local_generation_turn(
    agent: AgentVersion, messages: list[dict[str, Any]], run_id: str, credential: str | None, subject: str,
    response_evidence: dict[str, Any] | None = None,
) -> AsyncGenerator[Event, None]:
    from runtime.api import agent_access
    from runtime.execution import local_generation

    async def authorize() -> None:
        current = await rag_execution.current_principal(agent, credential, subject)
        if not await agent_access.allowed(agent.agent_id, current):
            raise local_generation.LocalGenerationError("LOCAL_GENERATION_AUTHORIZATION_LOST", "local model permission unavailable")

    try:
        await authorize()
        output = await local_generation.complete(agent, messages)
        await authorize()
        if await _stop_if_canceled(run_id):
            yield DoneEvent(run_id=run_id, stop_reason="cancelled")
            return
        # Keep execution-boundary evidence separate from the historical request
        # declaration. Older adapters/test doubles without a receipt gain none.
        receipt = output.get("execution_receipt")
        if response_evidence is not None and isinstance(receipt, dict):
            response_evidence["local_generation_execution_receipt"] = json.loads(json.dumps(receipt))
    except (local_generation.LocalGenerationError, RagError) as exc:
        yield ErrorEvent(code=exc.code, message=str(exc))
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    yield TextEvent(delta=output["text"])
    yield UsageEvent(model=output["model"], input_tokens=output["input_tokens"], output_tokens=output["output_tokens"])
    yield DoneEvent(run_id=run_id, stop_reason="end_turn")


async def _drive(
    run_id: str,
    agent: AgentVersion,
    subject: str,
    messages: list[dict[str, Any]],
    rs: tracing.RunSpan,
    credential: str | None = None,
    credential_subject: str | None = None,
    credential_expires_at: datetime | None = None,
) -> AsyncGenerator[Event, None]:
    """drive() 的实际执行体（步骤见 drive 的说明）；rs 为本次 drive 的根 span，模型轮次与工具调用的子 span 挂在其下。

    会话生命周期：harness 会话打开（或重放恢复）后登记到进程内活动 Run 注册表（loop.active），供取消 API
    中断；本次 drive 无论以何种方式结束（正常结束、挂起等待审批、出错、超过轮数上限、客户端断开），
    都在 finally 中注销并调用 harness.interrupt——drive 返回后不会再复用这个会话（续跑总是新开/重放会话），
    对 claude-sdk 而言这一步会结束后台 CLI 子进程，避免会话泄漏。
    """
    from runtime.execution import governed_profile, local_generation

    try:
        if governed_profile.enabled(agent):
            if len(messages) != 1 or set(messages[0]) != {"role", "content"} or messages[0].get("role") != "user":
                raise HTTPException(409, "governed quality requires one original synthetic user input")
            governed_profile.clean_input(agent, messages[0].get("content"))
    except HTTPException as exc:
        await _fail(run_id, "GOVERNED_QUALITY_INPUT_INVALID", str(exc.detail), "governed quality admission")
        yield ErrorEvent(code="GOVERNED_QUALITY_INPUT_INVALID", message="governed public input unavailable")
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    try:
        local_generation.validate(agent)
    except local_generation.LocalGenerationError as exc:
        await _fail(run_id, exc.code, str(exc), "local model configuration")
        yield ErrorEvent(code=exc.code, message=str(exc))
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    try:
        output_contract = output_schema.config_of(agent.config)
    except output_schema.OutputSchemaError as exc:
        await _fail(run_id, exc.code, str(exc), "output schema contract")
        yield ErrorEvent(code=exc.code, message=str(exc))
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    try:
        metering.config_of(agent.config)
    except metering.ContextConfigError as exc:
        await _fail(run_id, exc.code, str(exc), "model input contract")
        yield ErrorEvent(code=exc.code, message=str(exc))
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    harness = registry.get(agent.harness)
    try:
        output_schema.validate_harness(output_contract, harness)
    except output_schema.OutputSchemaError as exc:
        await _fail(run_id, exc.code, str(exc), "output schema contract")
        yield ErrorEvent(code=exc.code, message=str(exc))
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    try:
        assembled = await assemble(agent, subject, credential)
    except SkillVerifyError as exc:
        # Skill 加载前验签失败 / 已吊销 / 取不到包（S9.5，D144）：失败关闭，Run 以对应错误码失败，不在缺技能的情况下继续跑
        if await _stop_if_canceled(run_id):
            yield DoneEvent(run_id=run_id, stop_reason="cancelled")
            return
        await _fail(run_id, exc.code, exc.message, "skill verify")
        yield ErrorEvent(code=exc.code, message=exc.message)
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    if user_input.enabled(agent):
        # 平台工具 request_user_input（S7 §3）：按版本配置 user_input:true 注入（不改组装器），由工具代理在闸口前拦截
        assembled.tools.append(user_input.tool_for(agent))
        assembled.report["tools"] = [*assembled.report.get("tools", []), user_input.TOOL_NAME]
    from runtime.execution import draft_tools
    from runtime.quality import tool_evidence

    if draft_tools.enabled(agent):
        try:
            assembled.report["draft_tools"] = draft_tools.validate_specs(agent, assembled.tools)
        except HTTPException as exc:
            await _fail(run_id, "DRAFT_WRITE_PROFILE_UNAVAILABLE", str(exc.detail), "draft write admission")
            yield ErrorEvent(code="DRAFT_WRITE_PROFILE_UNAVAILABLE", message="Synthetic write profile unavailable")
            yield DoneEvent(run_id=run_id, stop_reason="error")
            return
    if tool_evidence.enabled(agent):
        try:
            assembled.report["quality_tools"] = tool_evidence.spec_binding(agent, assembled.tools)
        except HTTPException as exc:
            await _fail(run_id, "TOOL_QUALITY_PROFILE_UNAVAILABLE", str(exc.detail), "tool quality evidence")
            yield ErrorEvent(code="TOOL_QUALITY_PROFILE_UNAVAILABLE", message="Local tool quality profile unavailable")
            yield DoneEvent(run_id=run_id, stop_reason="error")
            return
    try:
        mounted = await resource_context.resolve_for_execution(agent, credential, subject)
        rag_result = await rag_execution.prepare(agent, messages, credential, subject)
    except (ResourceMountError, RagError) as exc:
        await _fail(run_id, exc.code, str(exc), "resource authorization")
        yield ErrorEvent(code=exc.code, message=str(exc))
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    system_parts = list(assembled.system_parts or [("system", assembled.system_prompt)])
    if mounted.content:
        assembled.system_prompt += mounted.content
        system_parts.append(("retrieval", mounted.content))
        assembled.report["resource_mounts"] = mounted.resources
        assembled.data_class = Level.highest([assembled.data_class, "internal"]).value
    rag_base_prompt = assembled.system_prompt
    rag_base_parts = list(system_parts)
    if rag_result is not None:
        assembled.system_prompt += rag_result.context
        system_parts.append(("retrieval", rag_result.context))
    spec = SessionSpec(
        run_id=run_id,
        agent_id=agent.agent_id,
        agent_version=agent.version,
        model_alias=agent.model_alias,
        system_prompt=assembled.system_prompt,
        subject=subject,
        tenant_id=agent.tenant_id,
        workspace_dir=f"{settings.workspace_dir}/{run_id}",
    )
    # Unknown hidden/native input must be rejected before opening a native session.
    try:
        initial_meter = metering.measure_request(
            agent=agent,
            system_prompt=spec.system_prompt,
            messages=messages,
            tools=assembled.tools,
            skills=assembled.skills,
            harness_name=harness.capabilities().name,
            loop_owner=harness.capabilities().loop_owner,
            system_parts=system_parts,
        )
    except metering.ContextConfigError as exc:
        await _fail(run_id, exc.code, str(exc), "model input contract")
        yield ErrorEvent(code=exc.code, message=str(exc))
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    if not initial_meter.complete:
        try:
            metering.enforce(agent.config, initial_meter)
        except (metering.ContextConfigError, metering.ContextBudgetError, local_generation.LocalGenerationError) as exc:
            async with SessionLocal() as meter_session:
                await EventLog(meter_session).append(run_id, RunEventType.CONTEXT_ASSEMBLED, initial_meter.payload() | assembled.report)
                await meter_session.commit()
            await _fail(run_id, exc.code, str(exc), "model input contract")
            yield ErrorEvent(code=exc.code, message=str(exc))
            yield DoneEvent(run_id=run_id, stop_reason="error")
            return
    initial_messages = list(messages)
    visibility = thinking_visibility(agent)
    p_sub, p_tenant, p_roles = principal_attrs(subject, credential, agent.tenant_id)
    rc = RunCtx(
        credential=credential,  # 终端用户令牌：工具经能力网关执行时换取 OBO 令牌，只在内存中
        credential_subject=credential_subject,
        credential_expires_at=credential_expires_at,
        run_id=run_id,
        agent=agent,
        spec=spec,
        # 只暴露组装结果中的工具：未在 Agent 快照里声明的工具不得执行，
        # 否则 admin 发布时的能力等级闸门可被绕过（声明只读、执行期却拿到高风险写）。
        tools_by_name={t.name: t for t in assembled.tools},
        gate=GateContext(
            subject=subject,
            agent_id=agent.agent_id,
            tenant_id=agent.tenant_id,
            run_id=run_id,
            deny_tools=set((agent.config or {}).get("redlines", {}).get("deny_tools", [])),
            agent_version=agent.version,
            principal_sub=p_sub,
            principal_tenant=p_tenant,
            roles=p_roles,
            resources=dict(assembled.resources),
            taint=taint_of("ok", assembled.data_class),
        ),
        history=list(messages),
        workspace=spec.workspace_dir or ".",
        skills=list(assembled.skills),
    )

    # 驱动开始前 Run 已被取消（如后台 Run 刚创建即被取消）：不再打开会话，直接以 cancelled 收尾。
    if await _stop_if_canceled(run_id):
        yield DoneEvent(run_id=run_id, stop_reason="cancelled")
        return

    # Hooks（S5）：平台在每轮边界执行 pre_model / post_model，工具代理执行 pre_tool / post_tool。快照中的 hooks
    # 配置发布时已校验；运行期仍不合规（如绕过发布）则失败关闭，不在没有 hook 的情况下继续跑。
    try:
        chain = HookChain.for_agent(agent.config, visibility)
    except HookConfigError as exc:
        await _fail(run_id, "HOOK_CONFIG_INVALID", str(exc), "hook config")
        yield ErrorEvent(code="HOOK_CONFIG_INVALID", message=str(exc))
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    rc.hooks = chain
    # 预算（DEF-1）：配置不合规同样失败关闭；配置了 budget 时轮数上限降为兜底
    try:
        budget = budget_of(agent)
    except ValueError as exc:
        await _fail(run_id, "BUDGET_CONFIG_INVALID", str(exc), "budget config")
        yield ErrorEvent(code="BUDGET_CONFIG_INVALID", message=str(exc))
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    max_rounds = MAX_TOOL_ROUNDS if budget is None else budget.max_rounds

    # ---- unknown tool result window ----
    # （结果未知窗口：日志里有某个 call_id 的 TOOL_EXECUTING，却没有对应的 TOOL_EXECUTED 与
    # TOOL_RESULT，说明工具已经开始执行但结果未落盘——它到底有没有产生副作用无从判断。
    # 这种情况下**禁止盲目重试**：必须转人工确认或与下游系统对账，因此把 Run 迁移到
    # input-required 并推一张对账卡片给前端，由人来决定补做还是跳过。）
    # 只读调用的孤儿 TOOL_EXECUTING 不算结果未知（S9）：作为尚无结果的调用在下面重执行；写调用全部列入对账卡（calls[]）。
    unknown: list[dict[str, Any]] = []
    operations: dict[str, dict[str, Any] | None] = {}  # 结果未知调用的写前登记行（t_tool_operation，失租旧 Worker 可能已写回结果）
    mismatch: str | None = None  # 初始消息与 RUN_CREATED 记录的指纹不一致
    async with SessionLocal() as s:
        log = EventLog(s)
        prior = await log.list(run_id)
        try:
            # 初始消息与事件日志绑定：API 层续跑已先行比对（不一致 409）；此处兜底直接调用 drive 的路径
            invariant.check_initial(prior, initial_messages)
        except invariant.InvariantViolation as exc:
            mismatch = str(exc)
        unknown = user_input.pending_reconciles(prior)
        for u in unknown:
            if u.get("operation_id"):
                op = await log.get_operation(u["operation_id"])
                operations[str(u["operation_id"])] = operation_view(op) if op is not None else None
        if unknown and mismatch is None:
            await _bind_trace(s, run_id, rs)
            await record_unknown_result(log, run_id, _reconcile_card(unknown, {}))
            await s.commit()
    if mismatch is not None:
        await _fail(run_id, "INVARIANT_VIOLATION", mismatch, "invariant")
        yield ErrorEvent(code="INVARIANT_VIOLATION", message=mismatch)
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    if unknown:
        # 对账卡附写前登记的状态（接管场景：失租旧 Worker 可能已执行完成并写回结果指纹，发起人据此一键确认）
        yield CardEvent(card_type=CardType.RECONCILIATION_REQUIRED, payload=_reconcile_card(unknown, operations))
        yield DoneEvent(run_id=run_id, stop_reason="awaiting")
        return

    session: SessionHandle | None = None  # 本次 drive 打开的 harness 会话；finally 据此注销并中断
    try:
        # ---- open or resume the session from the event log ----
        # （从事件日志判断本次是新开会话还是需要重放续跑；同时找出可能存在的挂起中工具调用。）
        pending_call: ToolUseEvent | None = None
        pending_batch: list[BatchItem] = []  # 续跑时同批中尚无结果的调用（并行批次，按 index 处理）
        async with SessionLocal() as s:
            log = EventLog(s)
            prior = await log.list(run_id)
            # 审批绑定信息随重放一并恢复：闸口放行还要再校验参数指纹与有效期，光有 call_id 不够。
            rc.gate.approved_call_ids = {
                e.payload["call_id"]: {"params_hash": e.payload.get("params_hash"), "expires_at": e.payload.get("expires_at")}
                for e in prior
                if e.type == RunEventType.TOOL_APPROVED
            }
            # 两级发现（S8.2）：已发现的工具随重放一并恢复（按 CAPABILITIES_DISCOVERED，不重新检索）
            discovery.restore(rc, prior)
            # 污点随重放一并恢复（ADR-0010）：否则续跑后的模型轮次会把机密内容原文写进 Trace，
            # 外发类工具也不再因 confidential 污点被收紧为需审批。
            rc.gate.taint |= _replayed_taint(prior, rc.tools_by_name)
            resulted = {e.payload["call_id"] for e in prior if e.type == RunEventType.TOOL_RESULT}
            for e in prior:
                # 找到"已请求但尚无结果"的工具调用：这是上次执行被挂起（等待审批 / 补充输入 / 对账）的位置，
                # 续跑时需要先完成它，而不是让 harness 重新决策。
                if e.type == RunEventType.TOOL_REQUESTED and e.payload["call_id"] not in resulted:
                    # pre_tool 改写过入参时按 effective_input 续跑（审批指纹也是按它算的）；重放不重跑 hook。
                    effective = e.payload["effective_input"] if "effective_input" in e.payload else e.payload.get("input", {})
                    pending_call = ToolUseEvent(call_id=e.payload["call_id"], tool_name=e.payload["tool"], input=effective)
                    batch = e.payload.get("batch")
                    if isinstance(batch, dict):
                        pending_batch = [it for it in pending_batch if it.batch.get("id") == batch.get("id")]
                        pending_batch.append(BatchItem(pending_call, batch))
                    else:
                        pending_batch = []
            replay = any(e.type in (RunEventType.TOOL_REQUESTED, RunEventType.MODEL_RESPONSE) for e in prior)
            try:
                if replay:
                    # 事件日志中已有过模型响应或工具请求，说明这是续跑：先按日志重建消息历史，
                    # 再让 harness 基于重放后的统一事件流重建会话（checkpoint via replay）。
                    rc.history = invariant.rebuild_messages(prior, initial_messages)
                    session = await harness.resume(spec, EventLog.project_unified_events(prior))
                else:
                    session = await harness.open_session(spec)
                from runtime.execution import builder_managed_definition as managed

                if managed.matches(agent):
                    harness.bind_credential(session, credential)
            except Exception as exc:
                if getattr(exc, "code", None) != POOL_EXHAUSTED:
                    raise
                # 进程池已满（S6）：可重试，未打开会话、未调用模型。新 Run 判为失败（客户端重发即新 Run）；续跑保持
                # working，发起人稍后可再次续跑。非流式 /v1/messages 据此返回 503。
                msg = f"harness '{agent.harness or settings.harness}' worker pool exhausted: {exc}"[:500]
                await log.append(run_id, RunEventType.RUN_ERROR, {"code": POOL_EXHAUSTED, "message": msg, "retryable": True})
                if not replay:
                    await log.transition(run_id, RunState.FAILED, POOL_EXHAUSTED)
                await s.commit()
                yield ErrorEvent(code=POOL_EXHAUSTED, message=msg, retryable=True)
                yield DoneEvent(run_id=run_id, stop_reason="error")
                return
            version_mismatch = _harness_version_mismatch(harness, session, agent)
            if version_mismatch is not None:  # 会话由 finally 中断回收
                await log.append(run_id, RunEventType.RUN_ERROR, {"code": HARNESS_VERSION_MISMATCH, "message": version_mismatch})
                await log.transition(run_id, RunState.FAILED, HARNESS_VERSION_MISMATCH)
                await s.commit()
                yield ErrorEvent(code=HARNESS_VERSION_MISMATCH, message=version_mismatch)
                yield DoneEvent(run_id=run_id, stop_reason="error")
                return
            active.register(run_id, harness, session, current_fence(run_id))  # 带租约纪元：失租中断只命中本纪元的会话
            await _bind_trace(s, run_id, rs)
            await log.transition(run_id, RunState.WORKING, "start")
            plan = metering.measure_request(
                agent=agent,
                system_prompt=spec.system_prompt,
                messages=rc.history,
                tools=assembled.tools,
                skills=assembled.skills,
                harness_name=harness.capabilities().name,
                loop_owner=harness.capabilities().loop_owner,
                system_parts=system_parts,
            )
            await log.append(run_id, RunEventType.CONTEXT_ASSEMBLED, plan.payload() | assembled.report)
            await s.commit()

        if pending_batch:  # 续跑同批中尚无结果的调用（审批通过 / 对账处置后 / 只读孤儿重执行），按批语义处理
            with tracing.tool_span("batch", str(pending_batch[0].batch.get("id")), parent=rs) as tspan:
                async for ev in handle_batch(rc, pending_batch, already_logged=True):
                    tracing.record_tool_event(tspan, ev)
                    yield ev
                tracing.record_hooks(tspan, rc.hook_records)
            if rc.suspended:
                return
        elif pending_call is not None:  # complete the interrupted (now approved) call before asking the harness again
            # （先补完此前被打断（现已获批准）的工具调用，再重新向 harness 请求下一轮。
            # already_logged=True：TOOL_REQUESTED（含 reasoning）与历史中的 tool_use 消息均已由重放恢复，不重复写。）
            with tracing.tool_span(pending_call.tool_name, pending_call.call_id, parent=rs) as tspan:
                async for ev in handle_tool(rc, pending_call, already_logged=True):
                    tracing.record_tool_event(tspan, ev)
                    yield ev
                tracing.record_tool_requested_seq(tspan, await _tool_requested_seq(run_id, pending_call.call_id))
                tracing.record_hooks(tspan, rc.hook_records)
            if rc.suspended:
                return

        # 传给适配器的 HookSet 只含它声明的 internal_hook_points（平台看不到的点），由同一条 hook 链包装而成；
        # 适配器侧的 hook 结论随本轮 MODEL_RESPONSE 的 hooks 记录（source=adapter）。
        adapter_hook_records: list[dict[str, Any]] = []
        hooks = chain.hookset(harness.capabilities().internal_hook_points, adapter_hook_records)
        parallel = parallel_enabled(agent, harness)
        for _round in range(max_rounds):
            # 每轮开始前检查 Run 是否已被取消 API 抢先置为 canceled（例如上一轮工具执行期间被取消）。
            if await _stop_if_canceled(run_id):
                yield DoneEvent(run_id=run_id, stop_reason="cancelled")
                return
            # 数据分级矩阵（S4.9 → S9 OPT-4 六通道，D152）：Run 的数据等级（污点中最高者）不被矩阵 model 通道准许发给该模型别名——
            # 不再把上下文发给该模型，以失败收尾（宁可中断，不让数据流向未授权的模型）。
            level = dc.run_level(rc.gate.taint)
            if not dc.model_allowed(agent.model_alias, level, settings):
                msg = f"model '{agent.model_alias}' is not authorized for {level.value} data"
                async with SessionLocal() as s:
                    log = EventLog(s)
                    await log.append(run_id, RunEventType.RUN_ERROR, {"code": "DATA_CLASS_MODEL_BLOCKED", "message": msg})
                    await log.transition(run_id, RunState.FAILED, "data_class")
                    await s.commit()
                yield ErrorEvent(code="DATA_CLASS_MODEL_BLOCKED", message=msg)
                yield DoneEvent(run_id=run_id, stop_reason="error")
                return
            # 上下文压缩（DEF-2，D150）：history 超预算时在 MODEL_REQUEST 之前按边界压缩并事件化（CONTEXT_COMPACTED），
            # 重建与续跑据此得到同一份历史；摘要请求按本 Run 数据等级判定与附加字段。
            try:
                compaction = await compact.plan_compaction(
                    rc.history,
                    agent,
                    level,
                    model_allowed=lambda alias, lv: dc.model_allowed(alias, lv, settings),
                    request_extra=request_extra(level, compact.config_of(agent, settings).summary_model_alias),
                    cfg=settings,
                )
            except ValueError as exc:
                await _fail(run_id, "CONTEXT_CONFIG_INVALID", str(exc), "context config")
                yield ErrorEvent(code="CONTEXT_CONFIG_INVALID", message=str(exc))
                yield DoneEvent(run_id=run_id, stop_reason="error")
                return
            if compaction is not None:
                async with SessionLocal() as s:
                    await EventLog(s).append(run_id, RunEventType.CONTEXT_COMPACTED, compaction.payload())
                    await s.commit()
                rc.history = compaction.apply(rc.history)
            try:
                # Every invocation, including takeover/resume, rechecks the current human ACL.
                await resource_context.resolve_for_execution(agent, credential, subject)
                rag_result = await rag_execution.prepare(agent, rc.history, credential, subject)
                if rag_result is not None:
                    spec.system_prompt = rag_base_prompt + rag_result.context
                    system_parts = [*rag_base_parts, ("retrieval", rag_result.context)]
            except (ResourceMountError, RagError, metering.ContextConfigError, metering.ContextBudgetError) as exc:
                details = exc.details if isinstance(exc, metering.ContextBudgetError) else {}
                await _fail(run_id, exc.code, str(exc), "model input contract", **details)
                yield ErrorEvent(code=exc.code, message=str(exc))
                yield DoneEvent(run_id=run_id, stop_reason="error")
                return
            _configure_session(harness, session, parallel, request_extra(level, agent.model_alias))
            pre_model: HookOutcome | None = None
            async with SessionLocal() as s:
                log = EventLog(s)
                prior_log = await log.list(run_id)
                over = budget_exceeded(budget, prior_log) if budget is not None else None
                if over is not None:
                    # 超预算（DEF-1）：不再调用模型，Run failed。累计取自事件日志，接管 / 续跑不重置。
                    msg = f"run budget exceeded: {over['budget']} {over['used']}/{over['limit']}"
                    await log.append(run_id, RunEventType.RUN_ERROR, {"code": "BUDGET_EXCEEDED", "message": msg} | over)
                    await log.transition(run_id, RunState.FAILED, "budget")
                    await s.commit()
                    yield ErrorEvent(code="BUDGET_EXCEEDED", message=msg)
                    yield DoneEvent(run_id=run_id, stop_reason="error")
                    return
                try:
                    # 不变量校验：确认即将发给模型的 rc.history 与"从事件日志重建的历史"完全一致，
                    # 防止上下文被意外篡改或与事件日志脱节（保证可重放性/审计一致性）。
                    h = invariant.check(prior_log, initial_messages, rc.history)
                except invariant.InvariantViolation as e:
                    await log.append(run_id, RunEventType.RUN_ERROR, {"code": "INVARIANT_VIOLATION", "message": str(e)})
                    await log.transition(run_id, RunState.FAILED, "invariant")
                    await s.commit()
                    yield ErrorEvent(code="INVARIANT_VIOLATION", message=str(e))
                    yield DoneEvent(run_id=run_id, stop_reason="error")
                    return
                message_sources: list[str] = []
                invariant.rebuild_messages(prior_log, initial_messages, sources=message_sources)
                try:
                    request_meter = metering.measure_request(
                        agent=agent,
                        system_prompt=spec.system_prompt,
                        messages=rc.history,
                        tools=[*assembled.tools, *rc.discovered],
                        skills=assembled.skills,
                        harness_name=harness.capabilities().name,
                        loop_owner=harness.capabilities().loop_owner,
                        system_parts=system_parts,
                        message_sources=message_sources,
                    )
                    if rag_result is not None and rag_result.reference.generation is not None:
                        from runtime.rag.generation_policy import metering_parts

                        request_meter = metering.measure_local_generation(
                            agent=agent, parts=metering_parts(rag_result, tracing.last_user_text(rc.history), agent.system_prompt or "")
                        )
                    if local_generation.enabled(agent):
                        request_meter = metering.measure_local_generation(
                            agent=agent, parts=local_generation.prompt_parts(agent, rc.history)
                        )
                    metering.enforce(agent.config, request_meter)
                except (metering.ContextConfigError, metering.ContextBudgetError) as exc:
                    details = exc.details if isinstance(exc, metering.ContextBudgetError) else {}
                    await log.append(run_id, RunEventType.RUN_ERROR, {"code": exc.code, "message": str(exc), **details})
                    await log.transition(run_id, RunState.FAILED, "model input contract")
                    await s.commit()
                    yield ErrorEvent(code=exc.code, message=str(exc))
                    yield DoneEvent(run_id=run_id, stop_reason="error")
                    return
                round_no = sum(1 for e in prior_log if e.type == RunEventType.MODEL_REQUEST) + 1
                request_payload: dict[str, Any] = {
                    "model_alias": agent.model_alias,
                    "messages_hash": h,
                    "n_messages": len(rc.history),
                    "model_version": model_versions.request_evidence(agent.model_alias),
                    "context_metering": request_meter.payload(),
                    "resource_mounts": mounted.resources,
                }
                if local_generation.enabled(agent):
                    request_payload["local_generation"] = local_generation.evidence(agent, rc.history)
                input_limits = metering.config_of(agent.config)
                if input_limits.constrained:
                    request_payload["context_budget"] = {
                        "max_input_tokens": input_limits.max_input_tokens,
                        "limits": input_limits.limits,
                        "require_complete": input_limits.require_complete,
                    }
                if output_contract is not None:
                    request_payload["output_schema"] = output_contract.evidence()
                if chain.has(HookPoint.PRE_MODEL):
                    # pre_model 在每轮边界由平台执行（对所有适配器）；结论随 MODEL_REQUEST 落日志，续跑不重跑。
                    pre_model = await chain.run(HookPoint.PRE_MODEL, _pre_model_payload(prior_log, agent, h, rc))
                    request_payload["hooks"] = pre_model.records
                if rag_result is not None:
                    if rag_result.reference.generation is not None and not (pre_model is not None and pre_model.denied):
                        from runtime.rag.generation_policy import complete

                        try:
                            # Admission, budget, input limits and pre-model hooks precede actual inference.
                            await rag_execution.validate(agent, credential, subject)
                            diagnostic_scope = nullcontext()
                            if getattr(rag_result.reference.generation, "policy", None) in {
                                "bounded-cited-chat-json-v3",
                                "bounded-cited-chat-json-14b-v4",
                            }:
                                from runtime.api.workbench import user_scope
                                from runtime.execution.builder_local_diagnostics import verified_request_scope

                                verified = await rag_execution.current_principal(agent, credential, subject)
                                if verified.auth_method == "user" and verified.subject.startswith("human:"):
                                    from runtime.quality.common import config_digest

                                    diagnostic_scope = verified_request_scope(
                                        tenant_id=verified.tenant_id,
                                        subject=verified.subject,
                                        scope_id=user_scope(verified),
                                        credentials=(credential,) if credential else (),
                                        target_binding=(run_id, config_digest(agent), rag_result.reference.generation.policy),
                                    )
                            with diagnostic_scope:
                                rag_result = await complete(rag_result, tracing.last_user_text(rc.history), agent.system_prompt or "")
                            # Do not persist or expose generated text after a concurrent revocation.
                            await rag_execution.validate(agent, credential, subject)
                        except RagError as exc:
                            await log.append(run_id, RunEventType.RUN_ERROR, {"code": exc.code, "message": str(exc)})
                            await log.transition(run_id, RunState.FAILED, "local generation contract")
                            await s.commit()
                            yield ErrorEvent(code=exc.code, message=str(exc))
                            yield DoneEvent(run_id=run_id, stop_reason="error")
                            return
                    await log.append(run_id, RunEventType.RAG_RETRIEVED, rag_result.payload())
                model_request = await log.append(run_id, RunEventType.MODEL_REQUEST, request_payload)
                await s.commit()
            if pre_model is not None and pre_model.denied:
                msg = f"pre_model hook '{pre_model.denied_by}' denied: {pre_model.reason}"
                await _fail(run_id, "HOOK_DENIED", msg, "hook denied", hook=pre_model.denied_by, point=HookPoint.PRE_MODEL.value)
                tracing.record_hooks(rs.span, pre_model.records)
                yield ErrorEvent(code="HOOK_DENIED", message=msg)
                yield DoneEvent(run_id=run_id, stop_reason="error")
                return

            tool_calls: list[ToolUseEvent] = []  # 本轮模型请求的工具调用（未开启并行时至多一个）
            local_response_evidence: dict[str, Any] = {}
            final_response_seqs: list[int] = []
            text_parts: list[str] = []
            thinking_parts: list[str] = []
            harness_stop: str = "end_turn"  # harness 本轮的停止原因（DoneEvent.stop_reason），决定 Run 终态
            harness_error: ErrorEvent | None = None  # harness 本轮产出的最后一个错误事件
            harness_exc: Exception | None = None  # 消费 run_turn 时抛出的非预期异常
            output_validation = output_schema.TurnValidation()
            post_denied: HookOutcome | None = None  # post_model 拒绝：本轮输出不进历史，Run 判为失败
            prompt = tracing.last_user_text(rc.history)  # 本轮提示词取发给模型前历史里的最后一条用户消息
            # 配置了 post_model 时，本轮要下发给客户端的文本 / 思维 / 工具调用事件先按原顺序缓冲，post_model 通过后
            # （UsageEvent 处）再下发；拒绝则一律丢弃——否则被拒的文本已实时到达客户端。未配置时保持流式。
            held: list[Event] | None = [] if chain.has(HookPoint.POST_MODEL) else None
            with tracing.model_span(agent.model_alias, _round, parent=rs, model_request_seq=model_request.seq) as mspan:
                if pre_model is not None:
                    tracing.record_hooks(mspan, pre_model.records)
                # aclosing：无论正常结束、break、异常还是本生成器被关闭，都确定性地关闭 harness 的轮次生成器，
                # 不把清理留给 GC。协议声明的返回类型是 AsyncIterator，各适配器实际均为异步生成器（带 aclose）。
                turn = cast(
                    AsyncGenerator[Event, None],
                    rag_execution.turn(rag_result, run_id)
                    if rag_result is not None
                    else _local_generation_turn(agent, rc.history, run_id, credential, subject, local_response_evidence)
                    if local_generation.enabled(agent)
                    else harness.run_turn(
                        session,
                        TurnInput(messages=rc.history, tool_statuses=_tool_statuses(prior_log, rc.history)),
                        [*assembled.tools, *rc.discovered],  # 两级发现动态加入的工具追加在后（未开启发现时为空）
                        assembled.skills,
                        hooks,
                    ),
                )
                try:
                    async with aclosing(output_schema.guard_turn(turn, output_contract, run_id, output_validation)) as turn_events:
                        async for ev in turn_events:
                            if isinstance(ev, TextEvent):
                                text_parts.append(ev.delta)
                                if held is not None:
                                    held.append(ev)
                                else:
                                    yield ev
                            elif isinstance(ev, ThinkingEvent):
                                # 思维链一律随 MODEL_RESPONSE 进事件日志；可见性以 Agent 版本配置为准覆写，
                                # 是否下发给客户端由 API 层按 visibility 决定（internal 不下发）。
                                # summary（D4）：原始思维增量不下发，本轮结束时经 post_model 生成摘要后下发一条。
                                thinking_parts.append(ev.delta)
                                if visibility != "summary":
                                    shown = ev.model_copy(update={"visibility": visibility})
                                    if held is not None:
                                        held.append(shown)
                                    else:
                                        yield shown
                            elif isinstance(ev, ToolUseEvent):
                                if not parallel:
                                    tool_calls = [ev]  # 未开启并行：每轮只处理一个工具调用（同此前：以最后一个为准）
                                elif all(t.call_id != ev.call_id for t in tool_calls):
                                    tool_calls.append(ev)
                                if held is not None:
                                    held.append(ev)
                                else:
                                    yield ev
                            elif isinstance(ev, PLATFORM_ONLY_EVENTS):
                                # 工具结果、卡片、补充输入请求只能由平台（工具代理 / runner）产出：harness 产出的一律丢弃，
                                # 不转发客户端、不进模型历史，只记一条错误供审计，Run 继续执行。
                                async with SessionLocal() as s:
                                    await EventLog(s).append(
                                        run_id,
                                        RunEventType.RUN_ERROR,
                                        {
                                            "code": "HARNESS_FORGED_PLATFORM_EVENT",
                                            "message": f"harness emitted platform-only event '{ev.type}'; dropped",
                                            "event_type": ev.type.value,
                                        },
                                    )
                                    await s.commit()
                            elif isinstance(ev, UsageEvent):
                                # 收到用量事件视为本轮模型输出结束：落盘 MODEL_RESPONSE 事件，并把完整文本追加进历史。
                                payload: dict[str, Any] = {
                                    "text": "".join(text_parts),
                                    "usage": ev.model_dump(),
                                    "prompt_cache": tracing.prompt_cache_stats(ev, plan.stable_prefix_hash),
                                }
                                if local_response_evidence:
                                    payload.update(local_response_evidence)
                                    payload["local_generation_execution_binding"] = {
                                        "run_id": run_id,
                                        "model_request_seq": model_request.seq,
                                        "agent_id": agent.agent_id,
                                        "version": agent.version,
                                    }
                                from runtime.execution import builder_managed_definition as managed

                                if managed.matches(agent):
                                    payload["managed_builder"] = harness.response_evidence(session)
                                if output_contract is not None:
                                    payload["output_schema"] = output_contract.evidence() | {"status": output_validation.status}
                                if thinking_parts:
                                    payload["thinking"] = "".join(thinking_parts)
                                summary: str | None = None
                                hook_records: list[dict[str, Any]] = []
                                if chain.has(HookPoint.POST_MODEL) and (
                                    output_contract is None or output_validation.status in {"passed", "tool_turn"}
                                ):
                                    # post_model：结论与思维链摘要随 MODEL_RESPONSE 落日志（重放读日志，不重跑）。
                                    post = await chain.run(
                                        HookPoint.POST_MODEL,
                                        {
                                            "round": round_no,
                                            "model_alias": agent.model_alias,
                                            "text": payload["text"],
                                            "thinking": payload.get("thinking", ""),
                                            "tool_call": tool_calls[0].model_dump(mode="json") if tool_calls else None,
                                            **(
                                                {"tool_calls": [t.model_dump(mode="json") for t in tool_calls]}
                                                if len(tool_calls) > 1
                                                else {}
                                            ),
                                            "usage": ev.model_dump(mode="json"),
                                            "taint": sorted(rc.gate.taint),
                                        },
                                    )
                                    hook_records += post.records
                                    if post.denied:
                                        post_denied = post
                                        if payload["text"]:
                                            # 本轮输出不进历史：文本不入可重建历史，事件日志只留带密钥的指纹（同 raw_output_hmac）
                                            payload["withheld_text_hmac"] = hmac_json(payload["text"])
                                            payload["text"] = ""
                                    elif isinstance(post.overrides.get("thinking_summary"), str) and post.overrides["thinking_summary"]:
                                        summary = post.overrides["thinking_summary"]
                                        payload["thinking_summary"] = summary
                                hook_records += adapter_hook_records
                                adapter_hook_records.clear()
                                if hook_records:
                                    payload["hooks"] = hook_records
                                    tracing.record_hooks(mspan, hook_records)
                                async with SessionLocal() as s:
                                    model_response = await EventLog(s).append(run_id, RunEventType.MODEL_RESPONSE, payload)
                                    await s.commit()
                                final_response_seqs.append(model_response.seq)
                                tracing.record_usage(mspan, ev, model_response.seq, plan.stable_prefix_hash)
                                if text_parts and post_denied is None:
                                    rc.history.append({"role": "assistant", "content": "".join(text_parts)})
                                if held:
                                    if post_denied is None:
                                        for held_ev in held:
                                            yield held_ev
                                    held.clear()
                                if summary is not None and visibility == "summary":
                                    yield ThinkingEvent(delta=summary, visibility="summary")
                                yield ev
                            elif isinstance(ev, ErrorEvent):
                                # harness 的错误（模型网关失败、SDK 异常等）：进事件日志供审计，并转发客户端；
                                # 是否把 Run 判为失败由随后的 DoneEvent.stop_reason 决定。
                                harness_error = ev
                                async with SessionLocal() as s:
                                    failure_payload = {"code": ev.code, "message": ev.message, "retryable": ev.retryable}
                                    if agent.harness == "semantic-builder":
                                        from runtime.execution import builder_semantic_managed_v1
                                        if builder_semantic_managed_v1.matches(agent):
                                            failure_payload["semantic_response"] = harness.response_evidence(session)
                                    await EventLog(s).append(run_id, RunEventType.RUN_ERROR, failure_payload)
                                    await s.commit()
                                yield ev
                            elif isinstance(ev, DoneEvent):
                                harness_stop = ev.stop_reason
                                mspan.set_attribute("gen_ai.response.finish_reasons", [ev.stop_reason])
                                break
                            else:
                                yield ev
                except Exception as exc:
                    # harness 抛出非预期异常（而不是以 ErrorEvent + done(error) 收尾）：先记下，循环外统一判为失败，
                    # 否则 Run 会卡在 working。只捕获 Exception：GeneratorExit（客户端断开）与 CancelledError 照常上抛。
                    harness_exc = exc
                    tracing.mark_error(mspan, exc)
                # ADR-0010 / OPT-4：观测通道按 Run 数据等级——public 记原文，internal 脱敏（redact_pii）后记录，
                # confidential（或矩阵未准许）只记元数据，不记提示词/补全原文。
                tracing.record_model_content(
                    mspan, prompt, "".join(text_parts), mode=dc.observe_mode(dc.run_level(rc.gate.taint), settings)
                )

            if await _stop_if_canceled(run_id):
                # 本轮进行期间 Run 被取消 API 抢先置为 canceled（取消 API 同时中断了 harness）：
                # 终态不再迁移，直接以 cancelled 收尾，也不再执行本轮请求的工具。
                yield DoneEvent(run_id=run_id, stop_reason="cancelled")
                return
            if harness_exc is not None:
                message = f"{type(harness_exc).__name__}: {harness_exc}"
                async with SessionLocal() as s:
                    log = EventLog(s)
                    await log.append(run_id, RunEventType.RUN_ERROR, {"code": "HARNESS_EXCEPTION", "message": message})
                    await log.transition(run_id, RunState.FAILED, "harness exception")
                    await s.commit()
                yield ErrorEvent(code="HARNESS_EXCEPTION", message=message)
                yield DoneEvent(run_id=run_id, stop_reason="error")
                return
            if post_denied is not None:
                # post_model 拒绝：本轮文本未进历史、请求的工具不执行，Run 判为失败。
                msg = f"post_model hook '{post_denied.denied_by}' denied: {post_denied.reason}"
                await _fail(run_id, "HOOK_DENIED", msg, "hook denied", hook=post_denied.denied_by, point=HookPoint.POST_MODEL.value)
                yield ErrorEvent(code="HOOK_DENIED", message=msg)
                yield DoneEvent(run_id=run_id, stop_reason="error")
                return
            if harness_stop == "error" or (harness_error is not None and not tool_calls):
                # harness 以错误收尾（或报错且未请求工具）：Run 判为失败，不能落成 completed。
                code = harness_error.code if harness_error is not None else "HARNESS_ERROR"
                async with SessionLocal() as s:
                    log = EventLog(s)
                    if harness_error is None:
                        # 以 error 收尾却没产出任何 ErrorEvent：补记一条错误，保证失败的 Run 在事件日志里有据可查。
                        await log.append(
                            run_id,
                            RunEventType.RUN_ERROR,
                            {"code": "HARNESS_ERROR", "message": "harness stopped with error but emitted no error event"},
                        )
                    await log.transition(run_id, RunState.FAILED, code)
                    await s.commit()
                yield DoneEvent(run_id=run_id, stop_reason="error")
                return
            if harness_stop == "cancelled":
                if active.interrupt_reason(run_id, session) == active.REASON_LEASE_LOST:
                    # 失租自我隔离中断了本会话（Run 并未被取消）：不能迁 canceled——按失租处理，交给接管者续跑
                    raise LeaseLost(f"run {run_id}: harness interrupted after the lease was lost")
                # harness 被中断（取消 API / 跨节点取消）或自行以 cancelled 收尾：Run 迁移到 canceled 终态。
                async with SessionLocal() as s:
                    log = EventLog(s)
                    await log.append(run_id, RunEventType.RUN_DONE, {"stop_reason": "cancelled"})
                    await log.transition(run_id, RunState.CANCELED, "interrupted")
                    await s.commit()
                yield DoneEvent(run_id=run_id, stop_reason="cancelled")
                return
            if not tool_calls:
                # 本轮模型没有请求任何工具：视为对话正常结束，Run 迁移到 completed。
                # 输出因长度上限被截断（max_tokens）时仍视为完成，但停止原因如实记录，便于客户端提示。
                stop: Literal["end_turn", "max_tokens"] = "max_tokens" if harness_stop == "max_tokens" else "end_turn"
                async with SessionLocal() as s:
                    log = EventLog(s)
                    await log.append(
                        run_id,
                        RunEventType.RUN_DONE,
                        {
                            "stop_reason": stop,
                            **({"final_response_seq": final_response_seqs[0]} if len(final_response_seqs) == 1 else {}),
                        },
                    )
                    await log.transition(run_id, RunState.COMPLETED, stop)
                    await s.commit()
                yield DoneEvent(run_id=run_id, stop_reason=stop)
                return

            if len(tool_calls) > 1:
                # 并行工具调用（S9，D149）：同一轮的多个调用作为一批——逐条过闸口、只读并发、写按序串行、待审批合成一张卡
                batch_id = uuid.uuid4().hex[:16]
                items = [BatchItem(t, {"id": batch_id, "index": i, "size": len(tool_calls)}) for i, t in enumerate(tool_calls)]
                with tracing.tool_span("batch", batch_id, parent=rs) as tspan:
                    async for ev in handle_batch(rc, items, reasoning="".join(thinking_parts) or None):
                        tracing.record_tool_event(tspan, ev)
                        yield ev
                    tracing.record_hooks(tspan, rc.hook_records)
                if rc.suspended:
                    return
                continue
            tool_call = tool_calls[0]
            with tracing.tool_span(tool_call.tool_name, tool_call.call_id, parent=rs) as tspan:
                # 本轮的思维链随工具调用进入可重建历史（tool_use 消息的 reasoning 字段），供需要回传推理的模型使用。
                try:
                    async for ev in handle_tool(rc, tool_call, reasoning="".join(thinking_parts) or None):
                        tracing.record_tool_event(tspan, ev)
                        yield ev
                    tracing.record_tool_requested_seq(tspan, await _tool_requested_seq(run_id, tool_call.call_id))
                    tracing.record_hooks(tspan, rc.hook_records)
                except StaleWriter:
                    # A lost fence is never authority to fabricate a failure result.
                    raise
                except Exception as exc:
                    from runtime.execution import builder_managed_definition as managed

                    declared = rc.tools_by_name.get(tool_call.tool_name)
                    if not managed.matches(rc.agent) or declared is None or declared.risk_level != "read":
                        raise
                    if await _stop_if_canceled(run_id):
                        yield DoneEvent(run_id=run_id, stop_reason="cancelled")
                        return
                    code = "MANAGED_BUILDER_TOOL_CONTRACT" if isinstance(exc, (ValueError, TypeError)) else "MANAGED_BUILDER_TOOL_FAILED"
                    message = "Managed planning tool did not complete; inspect the original Run before continuing."
                    async with SessionLocal() as s:
                        current = await s.get(Run, run_id, populate_existing=True)
                        if current is None:
                            raise
                        terminal = RunState(current.state)
                        if not terminal.terminal:
                            if terminal != RunState.WORKING:
                                raise
                            log = EventLog(s)
                            prior = await log.list(run_id)
                            requested = any(
                                e.type == RunEventType.TOOL_REQUESTED and e.payload.get("call_id") == tool_call.call_id for e in prior
                            )
                            recorded = any(
                                e.type == RunEventType.TOOL_RESULT and e.payload.get("call_id") == tool_call.call_id for e in prior
                            )
                            if requested and not recorded:
                                await log.append(
                                    run_id,
                                    RunEventType.TOOL_RESULT,
                                    {
                                        "call_id": tool_call.call_id,
                                        "status": "error",
                                        "output": {"error": code},
                                        "output_ref": None,
                                        "data_class": "public",
                                    },
                                )
                            await log.append(run_id, RunEventType.RUN_ERROR, {"code": code, "message": message})
                            await log.transition(run_id, RunState.FAILED, "managed read tool exception")
                            await s.commit()
                            terminal = RunState.FAILED
                    if terminal == RunState.FAILED:
                        yield ErrorEvent(code=code, message=message)
                    yield DoneEvent(run_id=run_id, stop_reason="cancelled" if terminal == RunState.CANCELED else "error")
                    return
            if rc.suspended:
                return

        if await _stop_if_canceled(run_id):
            yield DoneEvent(run_id=run_id, stop_reason="cancelled")
            return
        # 达到最大工具往返轮数仍未结束：判为失败，避免模型/工具无限循环拖垮资源。
        async with SessionLocal() as s:
            log = EventLog(s)
            await log.append(run_id, RunEventType.RUN_ERROR, {"code": "MAX_TOOL_ROUNDS", "message": "tool loop limit reached"})
            await log.transition(run_id, RunState.FAILED, "max_rounds")
            await s.commit()
        yield ErrorEvent(code="MAX_TOOL_ROUNDS", message="tool loop limit reached")
        yield DoneEvent(run_id=run_id, stop_reason="error")
    finally:
        if session is not None:
            active.unregister(run_id, session)
            # shield：调用方取消本任务（如 SSE 客户端断开）时，中断仍会执行完毕，不被一并取消。
            await asyncio.shield(active.interrupt_quietly(harness, session, run_id))
