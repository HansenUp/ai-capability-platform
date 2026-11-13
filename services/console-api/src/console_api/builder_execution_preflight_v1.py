"""Pure support projection for the bounded local text profile; grants no access.

The pure ``preflight`` helper above stays unrouted with unchanged semantics.
Callers must obtain candidate/baseline/current catalog themselves and revalidate
authorization at save/execute. Legacy Runtime defaults stay untouched.

The selected-admission section at the bottom (selected-full-chain P0, 2026-11-11)
adds the execution-side Console wiring: fresh Runtime catalog+PDP admission for
the current saved target, strict reply validation, current-revision binding and
a publish-gate fresh re-verification helper. It never mutates versions.
"""
from __future__ import annotations

import re
from copy import deepcopy

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select

from . import builder_sessions, db, gateway_client, runtime_denials
from . import capability_catalog as capabilities
from .auth import Operator, Role, assert_assigned, require
from .builder_contracts import DraftPayload, canonical_json, payload_digest

PROTOCOL = "builder-execution-preflight-v1"


def preflight(candidate: dict, *, baseline: dict | None, authorized_tools: list[str]) -> dict:
    """Observe tool semantics without inserting defaults or rewriting the draft.

    authorized_tools must be freshly obtained by the current-human parent; this
    pure function cannot establish that freshness or authorize any operation.
    """
    draft = DraftPayload.model_validate(candidate).model_dump(mode="json")
    config = draft["config"]
    if (type(authorized_tools) is not list
            or any(type(x) is not str or not x.strip() for x in authorized_tools)
            or len(authorized_tools) != len(set(authorized_tools))):
        raise ValueError("Current authorized tool catalog invalid")
    if baseline is not None:
        if (type(baseline) is not dict or baseline.get("status") != "draft"
                or type(baseline.get("revision")) is not int or baseline["revision"] < 1):
            raise ValueError("Current draft baseline invalid")
        DraftPayload.model_validate({k: baseline[k] for k in ("system_prompt", "model_alias", "harness", "config")})
    tools = config.get("tools")
    mode, reason = "invalid", "BUILDER_TOOLS_INVALID"
    if "tools" not in config:
        mode = "inherit"
        reason = ("BUILDER_NEW_TARGET_INHERIT_UNAVAILABLE" if baseline is None
                  else "BUILDER_TEXT_TOOLS_INHERITED_UNSUPPORTED")
    elif (type(tools) is list and all(type(x) is str and x.strip() for x in tools)
          and len(tools) == len(set(tools))):
        mode = "selected" if tools else "none"
        reason = ("BUILDER_TOOL_NOT_CURRENTLY_AUTHORIZED" if set(tools) - set(authorized_tools)
                  else "BUILDER_TEXT_SELECTED_TOOLS_UNSUPPORTED" if tools else None)
    forbidden = {"rag", "synthetic_rag", "retrieval_config", "knowledge", "retrieval", "draft_tools",
                 "quality_tools", "draft_lifecycle", "quality_governed"}
    active = {"skills", "resource_mounts", "hooks", "model_versions", "user_input", "discovery", "summaries"}
    if reason is None and (forbidden.intersection(config) or any(config.get(k) for k in active)
                           or config.get("data_class", "public") != "public"):
        reason = "BUILDER_LOCAL_TEXT_PROFILE_INCOMPATIBLE"
    core = {"protocol": PROTOCOL, "candidate_digest": payload_digest(draft),
            "baseline_digest": payload_digest(baseline), "catalog_digest": payload_digest(authorized_tools),
            "tool_mode": mode, "selected_tools": deepcopy(tools) if type(tools) is list else [],
            "support": "supported_configuration" if reason is None else "unsupported",
            "reason_code": reason, "requires_current_authorization": True,
            "authorizes_actions": False, "execution_verified": False, "quality_eligible": False}
    canonical_json(core)
    return {**core, "preflight_digest": payload_digest(core)}


# ---- selected 执行准入（Console 侧接线，2026-11-11 selected-full-chain P0 / B2）----
# 纯 preflight 保持原语义不变；以下为执行准入的 Console 接线：读取当前已保存目标，
# 携当前用户令牌转发 Runtime fresh 目录+PDP 准入，严格校验回执并绑定当前 Console revision。
# 拒绝透传 Runtime 原因码（UNAVAILABLE/REVOKED/SCHEMA_STALE/UNSUPPORTED_TOOL）：两条 GET
# 路由渲染 {detail, code}（detail 保留 "CODE: " 前缀），Console 自身 502 敌意/不可用
# 也显式带 code=UNAVAILABLE；publish 闸门仍走全线 {detail} 口径。
# section48 观察 API 及其固定 False 语义不受本模块影响。

ADMISSION_PROTOCOL = "selected-admission-v1"
ADMISSION_FIELDS = ("system_prompt", "model_alias", "harness", "config")
# 既有首版准入网关工具集（C批C2后仅作 Console 侧同源派生不可达时的 fail-closed 回退基线，
# 与 Runtime compat.READ_TOOLS 同值同源；admitted scope 每次调用经 _fresh_admitted_tools
# 从网关目录 fresh 派生——binding(core) ∩ names ∩ published ∩ 租户，同 Runtime 通道）。
GATEWAY_ADMITTED_TOOLS = frozenset({"ticket.get", "ticket.search"})
CATALOG_ADMITTED_SOURCE = "gateway_catalog"
LEGACY_ADMITTED_SOURCE = "legacy_whitelist_fallback"
ADMITTED_SOURCES = frozenset({CATALOG_ADMITTED_SOURCE, LEGACY_ADMITTED_SOURCE, "not_applicable"})
_REPLY_KEYS = {
    "protocol",
    "agent_id",
    "version",
    "tenant_id",
    "subject",
    "config_digest",
    "tool_mode",
    "effective_tools",
    "admission",
    "catalog_digest",
    "admitted_tools_source",
    "executes_actions",
    "quality_eligible",
    "authorizes_actions",
    "snapshot_guaranteed",
    "execution_kind",
    "dispatch_state",
    "continuation_available",
    "recovery_semantics",
}
# C-SEL-15 回执三字段（Runtime 权威生成）。Console 只校验与透传，绝不补造：
# - execution_kind 必须等于**本次请求所声明 purpose** 对应的种类（D1 修正 2026-11-11）：
#   Console 在转发时显式声明 purpose（publish_gate|draft_run|formal_run|regression_child），
#   Runtime 按同一张映射表回执；两侧不再各从自己那张版本表推断（Console 的
#   t_console_agent_version 与 Runtime 的 t_agent_version 首次 0% 预发布时必然不同步）。
#   回执种类与所声明 purpose 矛盾/缺失/越域 → 仍按敌意 502 拒绝，绝不凑合通过。
# - 准入回执发生在任何派发之前，真实 dispatch_state 只能是 none；
# - 本 profile 无 attempt/Run 租约，恢复仅只读核对，continuation_available 必须 False；
# - recovery_semantics 必须显式标注 readonly_recovery。
EXECUTION_KINDS = frozenset({"draft_debug_run", "formal_run", "regression_child", "admission_only"})
DISPATCH_STATES = frozenset({"none", "prepared", "dispatched", "committed", "unknown", "canceled"})
# 与 Runtime selected_admission_v1.ADMISSION_PURPOSES 同一映射（键=purpose，值=execution_kind）。
ADMISSION_PURPOSES = {
    "publish_gate": "formal_run",
    "draft_run": "draft_debug_run",
    "formal_run": "formal_run",
    "regression_child": "regression_child",
}
# 未显式声明 purpose 时，本次准入按当前 Console 版本状态归入哪一类目的；未列出的
# 状态不声明 purpose（由 Runtime 只读回执 admission_only），不猜成 draft/formal。
PURPOSE_BY_VERSION_STATUS = {"draft": "draft_run", "published": "formal_run", "retired": "formal_run"}
ADMISSION_EXECUTION_KIND = "admission_only"
ADMISSION_DISPATCH_STATE = "none"
RECOVERY_SEMANTICS = "readonly_recovery"

router = APIRouter(route_class=capabilities.CatalogRoute)


class _AdmissionDenial(runtime_denials.Denial):
    """Runtime 拒绝/不可用的透传载体（保留原因码 ``code``）。

    实现已收敛到 ``runtime_denials.Denial``（单一出口）。刻意不改变 HTTPException
    语义：CatalogRoute 会把普通 HTTPException 展平为仅 ``{detail}`` 而丢掉 ``code``，
    本模块两条 GET 准入路由捕获它并用 ``_deny_response`` 渲染 ``{detail, code}``；
    publish 闸门口径由 ``assert_publish_fresh`` 显式转回 HTTPException（全线
    ``{detail}`` 错误体语义不变）。
    """

    def __init__(self, status_code: int, detail: str, code: str) -> None:
        super().__init__(status_code, detail, code)


# 本模块可原样透传的 Runtime 拒绝状态码（白名单外归一为 502 UNAVAILABLE）。
_DENIAL_STATUSES = frozenset({401, 403, 409, 422, 502})


def _runtime_denial(response: httpx.Response) -> runtime_denials.Denial | None:
    """Runtime 拒绝体严格校验：仅可归因的 ``{detail, code}`` 原样透传。

    规则由 ``runtime_denials.relay`` 统一实现：真实 Runtime 线（AdmissionRoute/
    ai_contract.ErrorDetail）恒带 ``code`` 且 detail 以 ``"CODE: "`` 前缀开头；
    尺寸/形状不符（非 JSON、缺 code、超长）返回 None，交由调用方按不可用
    fail-closed（502 UNAVAILABLE），不透传模糊拒绝。
    """
    return runtime_denials.relay(response, statuses=_DENIAL_STATUSES, derive_from_detail=False)


def _deny_response(denial: runtime_denials.Denial) -> JSONResponse:
    """拒绝响应保留 Runtime 原因码；no-store/Vary 仍由 CatalogRoute 统一补齐。"""
    return runtime_denials.render(denial)


async def _admission_snapshot(agent_id, version, op, session_id=None):
    """读取当前保存目标本身；准入回执绑定的就是这份 payload。"""
    async with db.SessionLocal() as session:
        await assert_assigned(session, op, agent_id)
        row = await session.scalar(
            select(db.AgentVersion)
            .where(
                db.AgentVersion.tenant_id == op.tenant,
                db.AgentVersion.agent_id == agent_id,
                db.AgentVersion.version == version,
            )
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise HTTPException(404, "saved Agent version unavailable")
        payload = DraftPayload.model_validate({key: getattr(row, key) for key in ADMISSION_FIELDS}).model_dump(mode="json")
        scope = None
        if session_id is not None:
            owned = await builder_sessions.owned_session(session, session_id, op)
            if (owned.agent_id, owned.version) != (agent_id, version):
                raise HTTPException(409, "Builder selected admission target changed")
            scope = [owned.id, owned.revision, owned.pending_action_id]
        return deepcopy({"revision": row.revision, "status": row.status, "payload": payload, "session": scope})


async def _fresh_admitted_tools(token: str, subject: str, agent_id: str, payload: dict, tenant: str) -> tuple[frozenset[str], str]:
    """Console 侧同源派生 admitted scope（C批C2）：经 ``GET /capabilities?subject=&agent=&names=``
    从网关目录 fresh 读取（与 Runtime ``compat._catalog`` 同一通道，双端同源不另建规则），
    返回 (admitted, source)。仅用于严格校验 Runtime 回执的期望行；执行准入的权威判定
    永远在 Runtime 的 catalog/decision 双读。

    网关不可达 / 形状不可核验 / 非 200 → fail-closed 回退既有首版白名单
    （legacy_whitelist_fallback）——不放开未知工具；派生与 Runtime 判定瞬时不一致时
    至多导致可重试的 502/409，绝不产生假通过。
    """
    cfg = payload.get("config") or {}
    names = cfg.get("tools")
    candidates = [name for name in names if isinstance(name, str) and name != "echo"] if isinstance(names, list) else []
    if not candidates:
        return frozenset(), "not_applicable"
    try:
        response = await gateway_client.request(
            "GET",
            "/capabilities",
            user_token=token,
            timeout_s=10,
            params={"subject": subject, "agent": agent_id, "names": ",".join(candidates)},
        )
    except gateway_client.GatewayError:
        return GATEWAY_ADMITTED_TOOLS, LEGACY_ADMITTED_SOURCE
    if response.status_code != 200 or len(response.content) > 131072:
        return GATEWAY_ADMITTED_TOOLS, LEGACY_ADMITTED_SOURCE
    try:
        body = response.json()
    except ValueError:
        return GATEWAY_ADMITTED_TOOLS, LEGACY_ADMITTED_SOURCE
    if (
        type(body) is not dict
        or body.get("subject") != subject
        or body.get("agent") != agent_id
        or type(body.get("tools")) is not list
    ):
        return GATEWAY_ADMITTED_TOOLS, LEGACY_ADMITTED_SOURCE
    found: set[str] = set()
    for raw in body["tools"]:
        if type(raw) is not dict or raw.get("tenant") != tenant or raw.get("name") not in candidates or raw["name"] in found:
            return GATEWAY_ADMITTED_TOOLS, LEGACY_ADMITTED_SOURCE
        if raw.get("risk_level") != "read":
            continue  # 目录内但非只读：仍在 bounded local read-only scope 之外
        found.add(raw["name"])
    return frozenset(found), CATALOG_ADMITTED_SOURCE


def _expected_admission(payload, admitted=None):
    """Console 侧期望：admitted scope 内的网关工具可被判可执行/可质量，且永不逐调用授权。

    ``admitted`` 缺省回退既有首版白名单（派生不可达时的同语义基线）；Runtime 回执中的
    admission 行必须与该期望逐名逐序一致，任何超集（未派生工具"混入"准入）都按敌意回执拒绝。
    """
    scope = GATEWAY_ADMITTED_TOOLS if admitted is None else admitted
    cfg = payload["config"]
    names = cfg.get("tools", ["echo"])
    mode = "inherit" if "tools" not in cfg else "selected" if cfg["tools"] else "none"
    gateway = [name for name in names if name in scope]
    return mode, names, gateway


def _validate_dispatch_fields(value, expected_kind: str) -> None:
    """C-SEL-15：三字段必须齐全、取值域合法且与本次声明目的对应，否则拒绝采纳。

    ``expected_kind`` 由本次请求所声明的 purpose 映射而来（与 Runtime 同一张表）；
    缺失、越域或与目的矛盾一律当敌意回执 502 UNAVAILABLE，绝不默认补齐。
    """
    kind = value.get("execution_kind")
    state = value.get("dispatch_state")
    if (
        type(kind) is not str
        or kind not in EXECUTION_KINDS
        or kind != expected_kind
        or type(state) is not str
        or state not in DISPATCH_STATES
        or state != ADMISSION_DISPATCH_STATE
        or value.get("continuation_available") is not False
        or value.get("recovery_semantics") != RECOVERY_SEMANTICS
    ):
        raise _AdmissionDenial(
            502, "UNAVAILABLE: Runtime selected admission dispatch semantics invalid", "UNAVAILABLE"
        )


def _validate_admission_reply(value, agent_id, version, op, subject, payload, expected_kind="admission_only", admitted=None):
    if (
        type(value) is not dict
        or set(value) != _REPLY_KEYS
        or value.get("protocol") != ADMISSION_PROTOCOL
        or value.get("agent_id") != agent_id
        or value.get("version") != version
        or value.get("tenant_id") != op.tenant
        or value.get("subject") != subject
        or value.get("config_digest") != payload_digest(payload)
        or value.get("admitted_tools_source") not in ADMITTED_SOURCES
        or value.get("authorizes_actions") is not False
        or value.get("snapshot_guaranteed") is not False
        or type(value.get("catalog_digest")) is not str
        or re.fullmatch(r"[a-f0-9]{64}", value["catalog_digest"]) is None
    ):
        raise _AdmissionDenial(502, "UNAVAILABLE: Runtime selected admission binding invalid", "UNAVAILABLE")
    mode, names, gateway = _expected_admission(payload, admitted)
    if value.get("tool_mode") != mode or value.get("effective_tools") != names:
        raise _AdmissionDenial(502, "UNAVAILABLE: Runtime selected admission declaration invalid", "UNAVAILABLE")
    if value.get("executes_actions") is not bool(gateway) or value.get("quality_eligible") is not bool(gateway):
        raise _AdmissionDenial(502, "UNAVAILABLE: Runtime selected admission eligibility invalid", "UNAVAILABLE")
    admission = value.get("admission")
    if (
        type(admission) is not dict
        or set(admission) != {"decision", "reason_code", "tools"}
        or admission.get("decision") != "admitted"
        or admission.get("reason_code") is not None
        or type(admission.get("tools")) is not list
    ):
        raise _AdmissionDenial(502, "UNAVAILABLE: Runtime selected admission decision invalid", "UNAVAILABLE")
    rows = admission["tools"]
    if len(rows) != len(gateway) or any(
        type(row) is not dict
        or set(row) != {"name", "schema_digest", "decision"}
        or row.get("name") != name
        or row.get("decision") != "allow"
        or type(row.get("schema_digest")) is not str
        or re.fullmatch(r"[a-f0-9]{64}", row["schema_digest"]) is None
        for row, name in zip(rows, gateway, strict=True)
    ):
        raise _AdmissionDenial(502, "UNAVAILABLE: Runtime current admission decisions invalid", "UNAVAILABLE")
    _validate_dispatch_fields(value, expected_kind)


async def inspect_admission(
    agent_id: str,
    version: str,
    request: Request,
    op: Operator,
    *,
    expected_catalog_digest: str | None = None,
    session_id: str | None = None,
    purpose: str | None = None,
) -> dict:
    """对当前保存目标做 Runtime fresh 准入；无任何写副作用。

    ``purpose`` 是本次准入所服务的执行种类（publish_gate|draft_run|formal_run|
    regression_child），随请求显式发给 Runtime，回执的 execution_kind 必须恰好是它的
    映射值。未显式给出时按当前 Console 版本状态归入目的（draft→draft_run、
    published/retired→formal_run）；不在该表内的状态不声明目的。

    Runtime 拒绝（401/403/409/422/502，含原因码）原样透传 ``{detail, code}``
    （detail 保留 "CODE: " 前缀，不再被 Console 展平或替换）；敌意/不可用一律
    502 UNAVAILABLE。调用期间身份或目标漂移一律 409，绝不静默复用上一次准入。
    """
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if purpose is not None and purpose not in ADMISSION_PURPOSES:
        raise HTTPException(422, "selected admission purpose invalid")
    if set(request.query_params) - {"expected_catalog_digest"} or any(
        len(request.query_params.getlist(k)) != 1 for k in request.query_params
    ):
        raise HTTPException(400, "selected admission scope overrides are not accepted")
    if expected_catalog_digest is not None and re.fullmatch(r"[a-f0-9]{64}", expected_catalog_digest) is None:
        raise HTTPException(422, "expected admission catalog digest invalid")
    token = capabilities._token(request)
    subject = await capabilities._identity(token, op)
    before = await _admission_snapshot(agent_id, version, op, session_id)
    # C批C2：Console 侧同源 fresh 派生 admitted scope（仅用于严格校验 Runtime 回执；
    # 不可达 fail-closed 回退既有白名单）。Runtime 侧独立派生并标注 admitted_tools_source，
    # 瞬时不一致至多 502/409 可重试，绝不放行。
    admitted, _source = await _fresh_admitted_tools(token, subject, agent_id, before["payload"], op.tenant)
    if purpose is None:
        purpose = PURPOSE_BY_VERSION_STATUS.get(before["status"])
    expected_kind = ADMISSION_PURPOSES.get(purpose, ADMISSION_EXECUTION_KIND)
    body = {"agent_id": agent_id, "version": version, "payload": before["payload"]}
    if purpose is not None:
        body["purpose"] = purpose
    if expected_catalog_digest is not None:
        body["expected_catalog_digest"] = expected_catalog_digest
    try:
        async with httpx.AsyncClient(timeout=20, transport=capabilities._runtime_transport, follow_redirects=False) as client:
            response = await client.post(
                capabilities._runtime_base() + "/v1/builder/selected-admission",
                headers={"Authorization": "Bearer " + token},
                json=body,
            )
    except httpx.HTTPError:
        raise _AdmissionDenial(502, "UNAVAILABLE: Runtime selected admission unavailable", "UNAVAILABLE") from None
    if response.status_code != 200:
        denial = _runtime_denial(response)
        if denial is not None:
            # 统一出口透传 Runtime 拒绝：状态码与 {detail, code} 均保持原样（含 502
            # UNAVAILABLE 的 "CODE: " 前缀，不再被通用文案替换）。形状不可归因则
            # 走下方显式不可核验出口。
            raise denial
    if response.status_code != 200 or len(response.content) > 131072:
        raise _AdmissionDenial(502, "UNAVAILABLE: Runtime selected admission unavailable", "UNAVAILABLE")
    try:
        value = response.json()
    except ValueError:
        raise _AdmissionDenial(502, "UNAVAILABLE: Runtime selected admission invalid", "UNAVAILABLE") from None
    _validate_admission_reply(value, agent_id, version, op, subject, before["payload"], expected_kind, admitted=admitted)
    if expected_catalog_digest is not None and value["catalog_digest"] != expected_catalog_digest:
        raise HTTPException(409, "current tool schema differs from the expected admission")
    if await capabilities._identity(token, op) != subject or payload_digest(
        await _admission_snapshot(agent_id, version, op, session_id)
    ) != payload_digest(before):
        raise HTTPException(409, "current admission target or identity changed; inspect again")
    return {
        **value,
        "console_binding": {
            "revision": before["revision"],
            "status": before["status"],
            "session_revision": before["session"][1] if before["session"] else None,
        },
    }


def publish_gate_required(payload) -> bool:
    """main.publish 接线用：该版本是否声明 selected 网关工具（需终审人授权 + fresh 准入）。

    C批C2：不再按静态白名单判定——任何非 echo 的 selected 工具都需发布闸门 fresh 准入
    （目录内工具由 Runtime 派生放行，目录外按 UNSUPPORTED_TOOL 拒绝），白名单外的自建
    目录工具不会绕过发布闸门。
    """
    cfg = payload["config"]
    names = cfg.get("tools")
    mode = "inherit" if "tools" not in cfg else "selected" if cfg["tools"] else "none"
    return mode == "selected" and any(isinstance(name, str) and name != "echo" for name in names)


async def assert_publish_fresh(agent_id: str, version: str, request: Request, op: Operator) -> dict | None:
    """发布闸门 fresh 重验（由父接线到 main.publish；本函数自身无写副作用）。

    未声明 selected 网关工具的版本不在准入范围，直接返回 None；其余版本必须
    通过一次 fresh 准入，否则以 Runtime 拒绝（REVOKED/SCHEMA_STALE/...）失败，
    版本行与 revision 保持不变。

    本次准入目的固定声明为 ``publish_gate``（D1 修正 2026-11-11）：发布闸门服务的
    是随后的正式发布/正式 Run 面，与"该版本此刻在 Runtime 是否已有版本行"无关；
    因此首次（从未推送的）draft 版本做 0% 预发布前的 fresh 准入同样能通过，不再
    因 Runtime 尚无版本行被误拒 502。撤权/目录漂移仍按 Runtime 原因码拒绝。
    """
    async with db.SessionLocal() as session:
        await assert_assigned(session, op, agent_id)
        row = await session.scalar(
            select(db.AgentVersion)
            .where(
                db.AgentVersion.tenant_id == op.tenant,
                db.AgentVersion.agent_id == agent_id,
                db.AgentVersion.version == version,
            )
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise HTTPException(404, "Agent version unavailable")
        names = (row.config or {}).get("tools")
    # C批C2：任何非 echo selected 工具都需 fresh 准入（含目录内自建工具）；目录外工具
    # 由 Runtime 按 UNSUPPORTED_TOOL 拒绝，发布闸门不因白名单外工具而跳过。
    if not isinstance(names, list) or not any(isinstance(n, str) and n != "echo" for n in names):
        return None
    try:
        return await inspect_admission(agent_id, version, request, op, purpose="publish_gate")
    except runtime_denials.Denial as denial:
        # 发布闸门保持全线 {detail} 错误体口径：状态与 detail 原样转回 HTTPException（不透传 code）。
        raise HTTPException(denial.status_code, denial.detail) from None


@router.get("/builder/sessions/{session_id}/selected-admission")
async def session_admission(
    session_id: str,
    request: Request,
    response: Response,
    expected_catalog_digest: str | None = None,
    op: Operator = Depends(require(Role.ADMIN)),
):
    response.headers["Cache-Control"] = "no-store"
    async with db.SessionLocal() as session:
        row = await builder_sessions.owned_session(session, session_id, op)
        agent_id, version = row.agent_id, row.version
    try:
        return await inspect_admission(
            agent_id, version, request, op, session_id=session_id, expected_catalog_digest=expected_catalog_digest
        )
    except runtime_denials.Denial as denial:
        return _deny_response(denial)


@router.get("/agents/{agent_id}/versions/{version}/selected-admission")
async def saved_version_admission(
    agent_id: str,
    version: str,
    request: Request,
    response: Response,
    expected_catalog_digest: str | None = None,
    op: Operator = Depends(require(Role.ADMIN)),
):
    response.headers["Cache-Control"] = "no-store"
    try:
        return await inspect_admission(agent_id, version, request, op, expected_catalog_digest=expected_catalog_digest)
    except runtime_denials.Denial as denial:
        return _deny_response(denial)
