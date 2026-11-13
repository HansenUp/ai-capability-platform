"""Opt-in local synthetic read-only tool evidence, never permission to replay writes.

The broker remains the sole executor. This module only validates its persisted
trace and produces hash-only, call-ID independent regression metadata.
"""

from __future__ import annotations

import math
import os
from dataclasses import replace
from typing import Any

from fastapi import HTTPException
from jsonschema import Draft202012Validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_contract import RiskLevel, SandboxLevel, ToolSpec
from runtime.api import auth
from runtime.api.auth import Principal
from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.config import settings
from runtime.guard import gate
from runtime.model_versions import _model_path
from runtime.quality import common
from runtime.state import db

POLICY = "local-readonly-tools-v1"
BINDING_SCHEMA = "local-readonly-tool-binding-v1"
SCHEMA = "local-readonly-tool-evidence-v1"
MAX_CALLS = 4
MAX_BYTES = 16_384
ALLOWED = frozenset({"ticket.search", "ticket.get"})
RULES = {
    "policy": POLICY,
    "tools": sorted(ALLOWED),
    "executor": "local-synthetic-no-business-effects",
    "risk": "read",
    "data_class": "public",
    "max_calls": MAX_CALLS,
    "max_json_bytes": MAX_BYTES,
    "call_order": "sequential-request-decision-executing-executed-result",
    "comparison": "exact-canonical-spec-input-output-hashes",
    "authorization": "current-jwt-user-or-authoritative-owner-without-inferred-claims",
    "service_owner_acl": "explicit-identity-or-unrestricted-no-group-role-inference",
    "unknown": "reject",
}


def enabled(agent: db.AgentVersion) -> bool:
    return "quality_tools" in (agent.config or {})


def bounded(agent: db.AgentVersion) -> bool:
    if not enabled(agent):
        return False
    cfg = agent.config or {}
    names = cfg.get("tools")
    if (
        cfg.get("quality_tools") != {"policy": POLICY}
        or _model_path(agent, settings) != "model_free"
        or not isinstance(names, list)
        or not names
        or len(names) > len(ALLOWED)
        or any(not isinstance(name, str) or name not in ALLOWED for name in names)
        or len(set(names)) != len(names)
        or cfg.get("data_class", "public") != "public"
        or any(
            cfg.get(key)
            for key in (
                "skills",
                "hooks",
                "discovery",
                "summaries",
                "user_input",
                "parallel_tool_calls",
                "resource_mounts",
                "knowledge",
                "retrieval",
                "rag",
            )
        )
        or agent.retrieval_config
    ):
        raise HTTPException(409, "local read-only tool quality configuration unsupported")
    if (
        os.environ.get("RUNTIME_SYNTHETIC_TOOL_QUALITY") != "1"
        or settings.runtime_env != "dev"
        or not auth.settings.auth_required
        or settings.tool_dispatch != "local"
        or db.engine.url.get_backend_name() != "sqlite"
    ):
        raise HTTPException(409, "local read-only tool quality profile unavailable")
    return True


def _safe_json(value: Any) -> str:
    try:
        rendered = common.digest(value)
        # The same strict serializer bounds arbitrary nested content and rejects NaN.
        import json

        if len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()) > MAX_BYTES:
            raise ValueError("too large")
        return rendered
    except (ValueError, TypeError, RecursionError) as exc:
        raise HTTPException(409, "tool quality evidence outside bounded JSON policy") from exc


def _safe_spec(spec: ToolSpec) -> None:
    if (
        spec.name not in ALLOWED
        or spec.risk_level != RiskLevel.READ
        or spec.data_class != "public"
        or spec.sandbox_level != SandboxLevel.READ_ONLY
        or spec.requires_idempotency_key
        or spec.capability_id != "cap." + spec.name
    ):
        raise HTTPException(409, "tool quality requires explicit public synthetic read-only tools")


def spec_binding(agent: db.AgentVersion, tools: list[ToolSpec]) -> dict[str, Any] | None:
    if not bounded(agent):
        return None
    declared = set(agent.config["tools"])
    selected = [tool for tool in tools if tool.name in declared]
    if len(selected) != len(declared) or {tool.name for tool in selected} != declared:
        raise HTTPException(409, "tool quality catalog incomplete")
    rows = []
    for tool in sorted(selected, key=lambda value: value.name):
        _safe_spec(tool)
        rows.append(
            {"name": tool.name, "schema_digest": _safe_json(tool.input_schema), "spec_digest": _safe_json(tool.model_dump(mode="json"))}
        )
    return {"schema": BINDING_SCHEMA, "policy_digest": common.digest(RULES), "tools": rows}


def current_binding(agent: db.AgentVersion) -> dict[str, Any]:
    if not bounded(agent):
        raise HTTPException(409, "tool quality profile unavailable")
    names = agent.config["tools"]
    result = spec_binding(agent, [LOCAL_TOOLS[name] for name in names if name in LOCAL_TOOLS])
    if result is None:
        raise HTTPException(409, "tool quality profile unavailable")
    return result


def _validate_binding(agent: db.AgentVersion, binding: Any) -> None:
    """Run 冻结绑定必须是本档规范形状且恰好覆盖声明工具集；不信任事件/持久化载荷的任意内容。"""
    names = sorted(agent.config["tools"])
    rows = binding.get("tools") if isinstance(binding, dict) else None
    if (
        not isinstance(binding, dict)
        or set(binding) != {"schema", "policy_digest", "tools"}
        or binding.get("schema") != BINDING_SCHEMA
        or binding.get("policy_digest") != common.digest(RULES)
        or not isinstance(rows, list)
        or len(rows) != len(names)
    ):
        raise HTTPException(409, "tool quality execution catalog evidence unavailable")
    for row, name in zip(rows, names, strict=True):
        if (
            not isinstance(row, dict)
            or set(row) != {"name", "schema_digest", "spec_digest"}
            or row.get("name") != name
            or any(
                not isinstance(row.get(key), str) or len(row[key]) != 64 or any(char not in "0123456789abcdef" for char in row[key])
                for key in ("schema_digest", "spec_digest")
            )
        ):
            raise HTTPException(409, "tool quality execution catalog evidence unavailable")


def _frozen_binding(agent: db.AgentVersion, events: list[Any]) -> dict[str, Any]:
    """执行时由 runner 写入 context.assembled 的权威绑定（Run 冻结值），多点出现时必须完全一致。"""
    actual = [event for event in events if event.type == "context.assembled"]
    if not actual:
        raise HTTPException(409, "tool quality execution catalog evidence unavailable")
    values = [event.payload.get("quality_tools") for event in actual]
    if any(value != values[0] for value in values):
        raise HTTPException(409, "tool quality execution catalog evidence unavailable")
    _validate_binding(agent, values[0])
    return values[0]


async def _fresh_binding(agent: db.AgentVersion, subject: str, user_token: str | None) -> dict[str, Any] | None:
    """按当前权威目录重算绑定；网关不可达返回 None（由调用方沿用本地注册表回退路径）。"""
    from runtime.assemble import assembler

    tools, reachable = await assembler.discover_core_tools_source(subject, agent.agent_id, agent.config["tools"], None, user_token)
    if not reachable:
        return None
    result = spec_binding(agent, tools)
    if result is None:
        raise HTTPException(409, "tool quality profile unavailable")
    return result


class CatalogDrift(Exception):
    """权威目录可达但已无法复现声明工具集（真实漂移，需重新固化）；与“环境不可用”区分。"""


async def preflight_binding(agent: db.AgentVersion, *, subject: str, user_token: str | None) -> tuple[dict[str, Any], bool]:
    """兼容预检用的当前绑定：与 ``confirmed_binding`` 同一规则，网关可达按权威目录重算，
    不可达沿用本地注册表回退（既有本地合成行为不变）。

    返回 (binding, authoritative)。权威目录可达却无法复现声明工具集属真实漂移，
    以 ``CatalogDrift`` 报告给调用方判为 recapture_required，不得冒称环境不可用。
    """
    try:
        fresh = await _fresh_binding(agent, subject, user_token)
    except HTTPException as exc:
        raise CatalogDrift(str(exc.detail)) from exc
    if fresh is None:
        return current_binding(agent), False
    return fresh, True


async def confirmed_binding(agent: db.AgentVersion, frozen: dict[str, Any], *, subject: str, user_token: str | None) -> dict[str, Any]:
    """Run 冻结绑定为权威：当前目录必须仍能复现同一绑定（漂移即拒绝，不静默接受）。

    网关可达：按权威目录重算并与冻结值逐字段比较，不相等即 409（目录漂移）。
    网关不可达：保持原有 LOCAL_TOOLS 回退比较路径，既有本地合成验收行为不变。
    """
    _validate_binding(agent, frozen)
    fresh = await _fresh_binding(agent, subject, user_token)
    if fresh is None:
        local = current_binding(agent)
        if local != frozen:
            raise HTTPException(409, "tool quality execution catalog evidence unavailable")
        return local
    if fresh != frozen:
        raise HTTPException(409, "tool quality execution catalog drift")
    return fresh


async def service_binding(agent: db.AgentVersion, frozen: dict[str, Any], *, subject: str) -> dict[str, Any]:
    """服务端复核（无终端用户令牌）复用报告已固化且可验证的 Run 冻结绑定。

    权威目录在服务态必须有终端用户令牌（网关对 X-AI-User-Token 缺失返回 401），
    发布闸门读的管理摘要没有也不得伪造用户身份。因此服务端不重算目录：
    ``_validate_binding`` 校验冻结绑定形状/策略摘要/声明工具覆盖，``_trace`` 逐调用
    校验参数 schema、params_hash 与调用顺序，数据集摘要再绑定该证据。目录一旦可达
    （开发态或显式注入目录）仍逐字段比较，漂移照旧 409 拒绝。缺证据、篡改、来源 Run
    不可核验仍由调用方（regression.evidence / _trace）拒绝，不放行。
    """
    _validate_binding(agent, frozen)
    fresh = await _fresh_binding(agent, subject, None)
    if fresh is None:
        return frozen
    if fresh != frozen:
        raise HTTPException(409, "tool quality execution catalog drift")
    return fresh


async def _current(agent: db.AgentVersion, principal: Principal) -> Principal:
    common.human(principal)
    if not principal.token:
        raise HTTPException(401, "tool quality signed user required")
    claims = await auth.verify_jwt(principal.token)
    expiry = claims.get("exp")
    if isinstance(expiry, bool) or not isinstance(expiry, (int, float)) or not math.isfinite(expiry):
        raise HTTPException(401, "tool quality user unavailable")
    import time

    if expiry <= time.time():
        raise HTTPException(401, "tool quality user unavailable")
    current = replace(auth.principal_from_claims(claims), token=principal.token)
    if current.subject != principal.subject or current.tenant_id != agent.tenant_id or current.tenant_id != principal.tenant_id:
        raise HTTPException(404, "tool quality source unavailable")
    async with db.SessionLocal() as session:
        latest = await common.authorize_snapshot(session, current, agent)
        if common.snapshot_digest(latest) != common.snapshot_digest(agent):
            raise HTTPException(409, "tool quality candidate changed")
    return current


async def _service_current(agent: db.AgentVersion, tenant_id: str | None, subject: str | None) -> str:
    """Use authoritative frozen owner only; never invent current JWT claims.

    This internal path is for service-authenticated report builders. Callers must
    take tenant/subject from the persisted regression, not an HTTP body.
    """
    from runtime.api import agent_access

    if (
        tenant_id != agent.tenant_id
        or not isinstance(subject, str)
        or not subject.startswith("human:")
        or not subject.removeprefix("human:")
        or len(subject) > 128
        or any(ord(char) < 32 for char in subject)
    ):
        raise HTTPException(404, "tool quality authoritative owner unavailable")
    async with db.SessionLocal() as session:
        latest = await session.scalar(
            select(db.AgentVersion).where(
                db.AgentVersion.tenant_id == tenant_id,
                db.AgentVersion.agent_id == agent.agent_id,
                db.AgentVersion.version == agent.version,
            )
        )
        if latest is None or common.snapshot_digest(latest) != common.snapshot_digest(agent):
            raise HTTPException(409, "tool quality candidate changed")
        if agent_access.enabled():
            access = await session.scalar(
                select(agent_access.AgentAccess).where(
                    agent_access.AgentAccess.tenant_id == tenant_id,
                    agent_access.AgentAccess.agent_id == agent.agent_id,
                )
            )
            if access is not None and (access.groups or access.roles or access.allowlist):
                # Role/group membership cannot be inferred from a historical JWT.
                # Explicit identity grants remain verifiable without claims.
                identities = {subject, subject.removeprefix("human:")}
                if not identities.intersection(access.allowlist):
                    raise HTTPException(409, "tool quality owner authorization requires current user claims")
    return subject


async def recheck(
    agent: db.AgentVersion,
    principal: Principal | None,
    evidence: dict[str, Any],
    *,
    tenant_id: str | None = None,
    subject: str | None = None,
) -> None:
    """Current tool-resource policy only; no tool call or stored argument replay.

    User requests reverify JWT. Service reports use an authoritative persisted
    owner and zero inferred roles/groups; this is not fresh user authorization.
    """
    current = await _current(agent, principal) if principal is not None else None
    owner = current.subject if current else await _service_current(agent, tenant_id, subject)
    frozen = evidence.get("binding")
    _validate_binding(agent, frozen)
    binding = (
        await confirmed_binding(agent, frozen, subject=owner, user_token=current.token)
        if current is not None
        else await service_binding(agent, frozen, subject=owner)
    )
    if evidence.get("binding") != binding:
        raise HTTPException(409, "tool quality catalog changed")
    cfg = agent.config or {}
    redlines = cfg.get("redlines") or {}
    if not isinstance(redlines, dict) or not isinstance(redlines.get("deny_tools", []), list):
        raise HTTPException(409, "tool quality redlines invalid")
    ctx = gate.GateContext(
        subject=owner,
        agent_id=agent.agent_id,
        agent_version=agent.version,
        tenant_id=agent.tenant_id,
        principal_sub=owner.removeprefix("human:"),
        principal_tenant=agent.tenant_id,
        roles=tuple(sorted(current.roles)) if current else (),
        deny_tools=set(redlines.get("deny_tools", [])),
    )
    for name in agent.config["tools"]:
        decision = await gate.evaluate(ctx, LOCAL_TOOLS[name], {}, "quality-current-authorization")
        if decision.decision != "allow":
            raise HTTPException(409, "tool quality current authorization unavailable")
    if current is not None:
        await _current(agent, current)
        if await confirmed_binding(agent, frozen, subject=owner, user_token=current.token) != binding:
            raise HTTPException(409, "tool quality catalog changed")
    else:
        await _service_current(agent, tenant_id, owner)
        if await service_binding(agent, frozen, subject=owner) != binding:
            raise HTTPException(409, "tool quality catalog changed")


def _trace(agent: db.AgentVersion, events: list[Any], binding_arg: dict[str, Any] | None = None) -> dict[str, Any]:
    if (
        not isinstance(events, list)
        or len(events) > 2000
        or any(
            not isinstance(event.type, str) or not isinstance(event.payload, dict) or type(event.seq) is not int or event.seq < 1
            for event in events
        )
    ):
        raise HTTPException(409, "tool quality event evidence invalid")
    if any(event.seq >= events[index + 1].seq for index, event in enumerate(events[:-1])):
        raise HTTPException(409, "tool quality event sequence invalid")
    binding = _frozen_binding(agent, events)
    # 未提供已复验绑定时（同步直调路径）沿用原有本地注册表比较，保持既有判据不变。
    expected = current_binding(agent) if binding_arg is None else binding_arg
    if binding != expected:
        raise HTTPException(409, "tool quality execution catalog evidence unavailable")
    actual = [event for event in events if event.type == "context.assembled"]
    frozen_rows = {row["name"]: row for row in binding["tools"]}
    records = [event for event in events if event.type.startswith("tool.")]
    stages = ["tool.requested", "tool.decision", "tool.executing", "tool.executed", "tool.result"]
    if not records or len(records) % len(stages) or len(records) > MAX_CALLS * len(stages):
        raise HTTPException(409, "tool quality trace incomplete")
    calls: list[dict[str, Any]] = []
    seen: set[str] = set()
    for offset in range(0, len(records), len(stages)):
        chunk = records[offset : offset + len(stages)]
        if [event.type for event in chunk] != stages:
            raise HTTPException(409, "tool quality call order invalid")
        request, decision, executing, executed, result = [event.payload for event in chunk]
        call_id, name, arguments = request.get("call_id"), request.get("tool"), request.get("input")
        if (
            not isinstance(call_id, str)
            or not call_id
            or call_id in seen
            or name not in agent.config["tools"]
            or not isinstance(arguments, dict)
            or request.get("risk_level") != "read"
            or any(payload.get("call_id") != call_id for payload in [decision, executing, executed, result])
            or any(key in request for key in ("effective_input", "hooks", "batch"))
            or any("hooks" in payload or payload.get("taint") for payload in [decision, executing, executed, result])
            or executing.get("tool") != name
            or executed.get("tool") != name
            or executing.get("operation_id") is not None
            or executing.get("credential_subject")
            or decision.get("decision") != "allow"
            or not isinstance(decision.get("policy_decision_id"), str)
            or not decision.get("policy_decision_id")
            or decision.get("sandbox_level") != "read-only"
            or result.get("status") != "ok"
            or result.get("data_class") != "public"
            or result.get("output_ref") is not None
            or result.get("artifact_data_class")
            or result.get("skill")
            or "output" not in result
            or min(event.seq for event in actual) >= chunk[0].seq
        ):
            raise HTTPException(409, "tool quality call evidence unsupported")
        seen.add(call_id)
        spec = LOCAL_TOOLS[name]
        _safe_spec(spec)
        # 参数按下述本地 schema 校验：冻结绑定的 schema_digest 必须与之相同，否则说明执行期 schema 不同源。
        if frozen_rows.get(name, {}).get("schema_digest") != _safe_json(spec.input_schema):
            raise HTTPException(409, "tool quality arguments schema unavailable")
        if list(Draft202012Validator(spec.input_schema).iter_errors(arguments)):
            raise HTTPException(409, "tool quality arguments do not match schema")
        input_digest, output_digest = _safe_json(arguments), _safe_json(result["output"])
        phash = gate.params_hash(arguments)
        if decision.get("params_hash") != phash or executing.get("params_hash") != phash:
            raise HTTPException(409, "tool quality parameter evidence mismatch")
        calls.append({"ordinal": len(calls) + 1, "tool": name, "input_digest": input_digest, "output_digest": output_digest})
    return {
        "schema": SCHEMA,
        "policy": POLICY,
        "policy_digest": common.digest(RULES),
        "binding": binding,
        "call_count": len(calls),
        "calls": calls,
    }


async def validate_run(
    session: AsyncSession,
    agent: db.AgentVersion,
    principal: Principal | None,
    events: list[Any],
    *,
    tenant_id: str | None = None,
    subject: str | None = None,
) -> dict[str, Any] | None:
    """Caller owns Run identity/completion/sequence and initial/final text checks."""
    if not bounded(agent):
        return None
    owner = principal.subject if principal is not None else subject
    if not isinstance(owner, str) or not owner:
        raise HTTPException(409, "tool quality authority unavailable")
    # Run 冻结的 quality_tools 绑定是权威来源；当前目录（可达则权威目录，否则本地回退）必须仍能复现它。
    # 服务端发布闸门没有终端用户令牌，只能按 Run 冻结绑定复核（见 service_binding）。
    frozen = _frozen_binding(agent, events)
    binding = (
        await confirmed_binding(agent, frozen, subject=owner, user_token=principal.token)
        if principal is not None
        else await service_binding(agent, frozen, subject=owner)
    )
    evidence = _trace(agent, events, binding)
    await recheck(agent, principal, evidence, tenant_id=tenant_id, subject=subject)
    return evidence


def stable_evidence(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or value.get("schema") != SCHEMA:
        raise HTTPException(409, "tool quality evidence invalid")
    # Metadata has no volatile call IDs, Run IDs or event seq: canonical hashes
    # still preserve exact tool/schema/argument/result order for a new Run.
    _safe_json(value)
    return value
