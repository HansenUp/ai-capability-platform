"""Fresh selected-tool execution admission (v1); observation stays separate.

This is the execution-side gate the section48 observation deliberately is not:
every call re-reads the current authorization catalog and PDP decisions over
the gateway (same ``_catalog``/``_decisions`` fresh channel and double-read as
``builder_tool_compatibility_v1``), binds the receipt to the exact payload
digest, and never trusts caller declarations or cached state. Admission only
decides whether dispatching a Run with the declared selected tools may start;
each actual tool call is still re-decided by the normal broker gate, so the
receipt never claims per-call authorization (``authorizes_actions`` stays
False and the observation API semantics are untouched).

Rejection reason codes: UNAVAILABLE (the policy source is unavailable → fail
closed, or the tool vanished from the catalog between the fresh double reads),
REVOKED (current PDP decision is deny/require_approval), SCHEMA_STALE
(catalog/decision double-read drift, or the caller's expected catalog digest
differs), UNSUPPORTED_TOOL (outside the admitted scope). C批C2
(capability-catalog, 2026-11-12): the admitted scope is derived fresh from the
gateway catalog (published ∩ tenant ∩ binding, read-only) via
``compat.derive_admitted_tools``; a tool absent from the readable catalog is
UNSUPPORTED_TOOL, and an unreachable catalog fails closed to the legacy
first-version whitelist {ticket.get, ticket.search} (annotated in the receipt
via ``admitted_tools_source``), never an open scope.

Dispatch points (P1-A, frozen C-SEL-11/C-SEL-12, 2026-11-11): ``admit_run`` is
the gate for a formal Run (``api.workbench_create.apply`` →
``runner.persist_run``) and for each quality-regression child Run
(``api.quality_regressions.execute``). It runs before Run/event/operation rows
exist, before any revision advance and before any model dispatch.

Default policy (written basis:
``docs/evidence/weekly-builder-delivery-20261113/selected-p0/b2-p1a-formal-run-admission.md``):
formal and regression dispatch are SAFE BY DEFAULT and env-independent — no
value of ``RUNTIME_SELECTED_ADMISSION`` (unset / "0" / "1") can let a revoked
selected tool set create a Run, because the gateway is already required for
those tools to execute. The flag keeps its earlier meaning for the dev-only
draft-debug profile (``draft_execution.validate_local``): explicit "1" enables,
unset keeps the compatibility default (off). Residual risk of that draft
default: a *draft* Run may still be created after revocation, every tool call is
still denied per call by the broker, and no formal Run is affected.
"""

from __future__ import annotations

import os

from fastapi import HTTPException

from runtime.api.auth import Principal

PROTOCOL = "selected-admission-v1"
REASONS = frozenset({"UNAVAILABLE", "REVOKED", "SCHEMA_STALE", "UNSUPPORTED_TOOL"})
ENFORCEMENT_FLAG = "RUNTIME_SELECTED_ADMISSION"

# ---- 回执派发语义（C-SEL-15）：字段由 Runtime 按调用方声明的准入目的回执 ----
# execution_kind：该准入所服务的执行种类。权威来源是**请求上下文**（调用方在
#   snapshot 中显式声明的 purpose），Runtime 只按固定映射回执，不再从某一侧表的
#   现状推断另一侧"应当看到什么"（D1 修正 2026-11-11：Console 侧的
#   t_console_agent_version 与 Runtime 侧的 t_agent_version 是两套持久化，首次
#   0% 预发布时 Runtime 尚无版本行，按表推断必然与 Console 期望矛盾并 502）。
#     publish_gate     → formal_run       （发布闸门：服务于随后的正式发布/正式Run面）
#     draft_run        → draft_debug_run
#     formal_run       → formal_run
#     regression_child → regression_child
#   未声明 purpose 时保留旧的持久化状态派生（draft → draft_debug_run、published →
#   formal_run、无行 → admission_only），仅供未声明目的的只读核对调用；Console 决策
#   路径恒显式声明 purpose，故该回退不参与任何跨服务一致性判定。purpose 越域一律
#   422 拒绝，绝不按空目的放行。
# dispatch_state：该回执对应的派发状态。准入回执发生在任何派发之前，真实事实是
#   "none"（本次回执未派发、未绑定 Run）；attempt 回执则按持久化 attempt.status
#   映射（DISPATCH_STATE_BY_ATTEMPT_STATUS）。
# continuation_available：本模块没有 attempt/Run 租约、owner 或重入保护，恢复只能
#   是对既有 attempt 的只读核对（GET/run-evidence），故恒为 False，并标注
#   recovery_semantics="readonly_recovery"；不得被读成"恢复执行/续跑/重投"。
EXECUTION_KINDS = frozenset({"draft_debug_run", "formal_run", "regression_child", "admission_only"})
DISPATCH_STATES = frozenset({"none", "prepared", "dispatched", "committed", "unknown", "canceled"})
EXECUTION_KIND_BY_VERSION_STATUS = {"draft": "draft_debug_run", "published": "formal_run"}
DISPATCH_STATE_BY_ATTEMPT_STATUS = {
    "PREPARED": "prepared",
    "EXECUTING": "dispatched",
    "COMMITTED": "committed",
    "FAILED_UNKNOWN": "unknown",
    "CANCELED": "canceled",
}
ADMISSION_EXECUTION_KIND = "admission_only"
ADMISSION_DISPATCH_STATE = "none"
DRAFT_DEBUG_EXECUTION_KIND = "draft_debug_run"
RECOVERY_SEMANTICS = "readonly_recovery"
# 本次准入目的（请求上下文）→ 回执 execution_kind。Console 与 Runtime 共用同一映射
# 键（purpose），因此不存在"各推一套"的余地：Console 声明 purpose 并只接受与之对应
# 的种类，Runtime 只按该映射回执，任何一方的越域/缺失都是显式拒绝而非静默补齐。
ADMISSION_PURPOSES = {
    "publish_gate": "formal_run",
    "draft_run": DRAFT_DEBUG_EXECUTION_KIND,
    "formal_run": "formal_run",
    "regression_child": "regression_child",
}


def dispatch_state_for_attempt(status: str) -> str:
    """Map a persisted draft-debug attempt status to its dispatch state (fail closed)."""
    state = DISPATCH_STATE_BY_ATTEMPT_STATUS.get(status)
    if state is None:
        raise ValueError("unmapped draft debug attempt status")
    return state


def dispatch_receipt(execution_kind: str, dispatch_state: str) -> dict:
    """Receipt fields for one dispatch fact set; enums are validated, never relaxed."""
    if execution_kind not in EXECUTION_KINDS or dispatch_state not in DISPATCH_STATES:
        raise ValueError("invalid dispatch receipt field")
    return {
        "execution_kind": execution_kind,
        "dispatch_state": dispatch_state,
        "continuation_available": False,
        "recovery_semantics": RECOVERY_SEMANTICS,
    }


class AdmissionRejected(HTTPException):
    """Rejection with a stable reason code; the "CODE: " detail prefix keeps the
    code visible through both the app-level ErrorDetail handler and route-level
    JSON rendering (runtime.api.views._CODE_PREFIX)."""

    def __init__(self, status_code: int, reason: str, detail: str) -> None:
        if reason not in REASONS:
            raise ValueError("unknown selected admission reason")
        super().__init__(status_code=status_code, detail=f"{reason}: {detail}")
        self.code = reason


def enforcement_enabled() -> bool:
    """Draft-profile admission enforcement (explicit dev gate, compatibility
    default off). Formal/regression dispatch never consults this: see
    ``admit_run`` and the module default-policy note."""
    return os.environ.get(ENFORCEMENT_FLAG) == "1"


def gateway_names(agent) -> list[str]:
    """Declared tool names that require gateway admission; echo stays local.

    C批C2（capability-catalog）：不再按静态 READ_TOOLS 过滤——任何非 echo 的
    selected 工具都需要 fresh 准入（safe-by-default 收紧，Q3 单点风险）；
    admitted scope 本身在 ``admit`` 内从网关目录 fresh 派生，目录外的工具按
    UNSUPPORTED_TOOL 拒绝。历史 ticket.* 路径行为不变。
    """
    cfg = getattr(agent, "config", None) or {}
    names = cfg.get("tools") if isinstance(cfg, dict) else None
    if not isinstance(names, list):
        return []
    return [name for name in names if isinstance(name, str) and name != "echo"]


def required(agent) -> bool:
    """Whether this agent needs fresh admission before a Run is dispatched:
    explicitly selected gateway tools that are not the governed write profile
    (that profile keeps its own current-human approval chain)."""
    if not gateway_names(agent):
        return False
    from . import draft_tools

    return not draft_tools.bounded(agent)


FORMAL_DISPATCH_ENFORCED = True


async def admit_run(agent, principal: Principal, *, purpose: str = "formal_run") -> dict | None:
    """Fresh admission immediately before a formal/regression Run is dispatched.

    SAFE BY DEFAULT (frozen C-SEL-11/C-SEL-12): when the agent declares gateway
    selected tools this always admits, and deliberately ignores
    ENFORCEMENT_FLAG, so no environment value can let a revoked selected tool
    set create a Run. Tools that need no gateway admission (``echo``/none, the
    governed write profile) return None without any gateway read.

    ``purpose`` is the caller's stated execution kind for this admission
    (``formal_run`` for a formal Run, ``regression_child`` for a quality child);
    the receipt echoes exactly that mapping (D1 single source of truth).

    Pure read: raises AdmissionRejected (403 UNAVAILABLE/REVOKED, 409
    SCHEMA_STALE, with a stable ``code``) before any Run, RunEvent,
    ToolOperation or model dispatch is created.
    """
    if not required(agent):
        return None
    return await admit_agent(agent, principal, purpose=purpose)


def execution_kind_for_purpose(snapshot: dict) -> str | None:
    """Stated purpose → execution_kind; None when the caller stated none.

    A stated purpose is the single source of truth for the receipt (never the
    current state of either side's version tables). An out-of-domain purpose is
    rejected instead of being ignored or defaulted.
    """
    if "purpose" not in snapshot:
        return None
    purpose = snapshot["purpose"]
    if type(purpose) is not str or purpose not in ADMISSION_PURPOSES:
        raise HTTPException(422, "selected admission purpose invalid")
    return ADMISSION_PURPOSES[purpose]


async def execution_kind_for(snapshot: dict, principal: Principal) -> str:
    """Legacy fallback: derive execution_kind from the persisted AgentVersion row.

    Only used for calls that state no ``purpose`` (read-only inspection of a raw
    endpoint request); Console decision paths always state one, so this fallback
    never decides a cross-service consistency question. No row means no persisted
    dispatch target, so the receipt is an inspection-only ``admission_only``.
    """
    from sqlalchemy import select

    from runtime.state import db

    async with db.SessionLocal() as session:
        status = await session.scalar(
            select(db.AgentVersion.status)
            .where(
                db.AgentVersion.tenant_id == principal.tenant_id,
                db.AgentVersion.agent_id == snapshot["agent_id"],
                db.AgentVersion.version == snapshot["version"],
            )
            .limit(1)
        )
    if not isinstance(status, str):
        return ADMISSION_EXECUTION_KIND
    return EXECUTION_KIND_BY_VERSION_STATUS.get(status, ADMISSION_EXECUTION_KIND)


async def admit_agent(agent, principal: Principal, *, purpose: str | None = None) -> dict:
    """Admission for a materialized agent snapshot (draft attempts carry the
    exact frozen payload; the receipt digest binds the admitted configuration)."""
    payload = {
        "system_prompt": agent.system_prompt,
        "model_alias": agent.model_alias,
        "harness": agent.harness,
        "config": agent.config or {},
    }
    snapshot = {"agent_id": agent.agent_id, "version": agent.version, "payload": payload}
    if purpose is not None:
        snapshot["purpose"] = purpose
    return await admit(snapshot, principal)


async def admit(snapshot: dict, principal: Principal) -> dict:
    """Fresh catalog + PDP admission for a declared selected tool set.

    Raises AdmissionRejected (403/409/502 with a reason code) on any rejection;
    a 200 receipt means dispatching may start and binds the exact config and
    catalog digests. Pure function of current state: no writes, no cache.
    """
    from . import builder_tool_compatibility_v1 as compat

    if (
        type(snapshot) is not dict
        or not {"agent_id", "version", "payload"} <= set(snapshot)
        or set(snapshot) - {"agent_id", "version", "payload", "profile", "expected_catalog_digest", "purpose"}
        or snapshot.get("profile", compat.PROFILE) != compat.PROFILE
    ):
        raise HTTPException(422, "selected admission snapshot invalid")
    # Stated purpose decides the receipt's execution_kind (validated before any
    # gateway read so an out-of-domain purpose is rejected, never defaulted).
    purpose_kind = execution_kind_for_purpose(snapshot)
    # purpose 只约束本次回执语义，不进入冻结载荷/目录绑定的校验面（compat 明确拒绝未知键）。
    payload, names, mode = compat.validate_snapshot(
        {key: value for key, value in snapshot.items() if key != "purpose"} | {"profile": compat.PROFILE}
    )
    current = await compat._fresh(principal)
    # C批C2（capability-catalog，2026-11-12）：admitted scope 不再是静态首版白名单，
    # 每次调用从网关目录 fresh 派生（binding(core) ∩ names ∩ published ∩ 租户，同
    # compat._catalog 通道）。目录内已发布自建工具（只读）可准入；目录不含 →
    # UNSUPPORTED_TOOL（fail-closed，语义自本批由旧 UNAVAILABLE 迁移为准入面判定）；
    # 目录不可达 → fail-closed 回退既有 {ticket.get, ticket.search} 基线并仅在 detail
    # 标注，不放开未知工具；随后的 catalog/decision 双读校验保持不变、仍是权威。
    gateway = [name for name in names if name != "echo"]
    source = "not_applicable"
    if gateway:
        admitted, source = await compat.derive_admitted_tools(snapshot, gateway, current)
        unsupported = sorted(name for name in gateway if name not in admitted)
        if unsupported:
            fallback = " (gateway catalog unreachable; legacy whitelist fallback)" if source == compat.LEGACY_ADMITTED_SOURCE else ""
            raise AdmissionRejected(
                403,
                "UNSUPPORTED_TOOL",
                "selected tools outside admitted local read-only scope" + fallback + ": " + ",".join(unsupported),
            )
    rows: list[dict] = []
    catalog: list[dict] = []
    if gateway:

        async def _fresh_catalog() -> list[dict]:
            # Catalog failures are availability failures (missing/unreadable
            # current tool), never revocations of a previously granted decision.
            try:
                return await compat._catalog(snapshot, gateway, current)
            except HTTPException as exc:
                raise AdmissionRejected(502 if exc.status_code == 502 else 403, "UNAVAILABLE", str(exc.detail)) from exc

        async def _fresh_decisions(read: list[dict]) -> list[dict]:
            # A non-allow current decision (deny / require_approval) is the
            # revocation exit; an unreachable policy source fails closed.
            try:
                return await compat._decisions(snapshot, read, current)
            except HTTPException as exc:
                if exc.status_code == 502:
                    raise AdmissionRejected(502, "UNAVAILABLE", str(exc.detail)) from exc
                raise AdmissionRejected(403, "REVOKED", str(exc.detail)) from exc

        catalog = await _fresh_catalog()
        rows = await _fresh_decisions(catalog)
        after = await _fresh_catalog()
        again = await _fresh_decisions(after)
        if compat.digest(catalog) != compat.digest(after) or compat.digest(rows) != compat.digest(again):
            raise AdmissionRejected(409, "SCHEMA_STALE", "tool schema changed; read current admission again")
    await compat._fresh(principal)
    bound = {
        "tenant_id": current.tenant_id,
        "subject": current.subject,
        "agent_id": snapshot["agent_id"],
        "version": snapshot["version"],
        "config_digest": compat.digest(payload),
        "tool_mode": mode,
        "catalog": catalog,
    }
    catalog_digest = compat.digest(bound)
    if snapshot.get("expected_catalog_digest", catalog_digest) != catalog_digest:
        raise AdmissionRejected(409, "SCHEMA_STALE", "current tool schema differs from the expected admission")
    return {
        "protocol": PROTOCOL,
        "agent_id": snapshot["agent_id"],
        "version": snapshot["version"],
        "tenant_id": current.tenant_id,
        "subject": current.subject,
        "config_digest": compat.digest(payload),
        "tool_mode": mode,
        "effective_tools": names,
        "admission": {"decision": "admitted", "reason_code": None, "tools": rows},
        "catalog_digest": catalog_digest,
        # C批C2：本次 admitted scope 的来源（gateway_catalog=网关目录 fresh 派生；
        # legacy_whitelist_fallback=目录不可达时回退既有首版白名单；not_applicable=未声明
        # 任何网关工具）。Console 侧只校验取值域并透传，绝不补造。
        "admitted_tools_source": source,
        "executes_actions": bool(gateway),
        "quality_eligible": bool(gateway),
        "authorizes_actions": False,
        "snapshot_guaranteed": False,
        **dispatch_receipt(
            purpose_kind if purpose_kind is not None else await execution_kind_for(snapshot, principal),
            ADMISSION_DISPATCH_STATE,
        ),
    }
