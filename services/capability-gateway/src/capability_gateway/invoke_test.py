"""调用测试台（F3-MCP-05/06）：选工具 → 真实调用 → 原始/脱敏预览 + 耗时 + 审计留痕。

与 ``/invoke`` 的区别（判据 F3-MCP-06 + B3-R4）：
- **不是 Run**：不创建 Run / RunEvent / ToolOperation（网关侧本就没有这些表；Runtime 侧不参与）；
- **test invocation 标记由服务端强制附加**（``X-AI-Test-Invocation: 1``），随请求到达连接器侧可核验；
  客户端无法关闭或伪造其他取值；
- **写级默认拒绝**：``risk_level != read`` 的能力必须显式 ``dry_run_declared=true``，且能力须声明
  ``supports_dry_run``；否则 409（``write_dry_run_required`` / ``dry_run_unsupported``）并留审计行；
- 每次试跑（成功或拒绝）都落一条 append-only 审计（``cg_invoke_test``），含脱敏预览、输出摘要与耗时；
- PDP 判定与 ``require_compliant_tool`` 全部生效（测试台不是绕过闸口的旁路）。
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from capability_gateway import act, config, connectors, policy, state
from capability_gateway.auth import Caller, require_runtime_client, require_admin_or_service
from capability_gateway.catalog import InvokeTestRecord
from capability_gateway.errors import GatewayError, responses
from capability_gateway.policy import AgentRef

router = APIRouter()
TEST_HEADER = "X-AI-Test-Invocation"
# 测试台代发起 Run 主体：固定虚拟身份（不是真实 AgentVersion），审计里如实可见
BENCH_AGENT_ID = "capability-test-bench"
BENCH_AGENT_VERSION = "0"
_SENSITIVE_KEYS = ("phone", "mobile", "email", "id_card", "idcard", "address", "name", "token", "secret", "password", "authorization")


class InvokeTestIn(BaseModel):
    """测试台调用请求：参数 + 写级 dry_run 显式声明。"""

    arguments: dict[str, Any] = Field(default_factory=dict)
    dry_run_declared: bool = False  # 写级能力必须显式声明 true（默认拒绝）
    subject: str = Field(default="", max_length=128)  # 开发态发起主体；已配置 Keycloak 时以 X-AI-User-Token 为准


class InvokeTestOut(BaseModel):
    """试跑回执：业务结果 + 脱敏预览 + 耗时 + 审计引用（test_invocation 恒为 true）。"""

    ok: bool
    status_code: int
    output: Any
    preview: Any
    duration_ms: float
    test_invocation: bool = True
    audit_id: str
    capability_id: str


def _redact(value: Any, *, depth: int = 0) -> Any:
    """脱敏预览：敏感键掩码、长文本截断、列表取样、限制深度（原文不入审计）。"""
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in list(value.items())[:20]:
            if any(mark in str(k).lower() for mark in _SENSITIVE_KEYS):
                out[str(k)] = "***"
            else:
                out[str(k)] = _redact(v, depth=depth + 1)
        return out
    if isinstance(value, list):
        return [_redact(v, depth=depth + 1) for v in value[:3]] + (["…"] if len(value) > 3 else [])
    if isinstance(value, str):
        return value[:120] + ("…" if len(value) > 120 else "")
    if isinstance(value, int | float | bool) or value is None:
        return value
    return str(value)[:120]


def _digest(value: Any) -> str:
    canon = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


async def _audit(rec: InvokeTestRecord) -> InvokeTestRecord:
    return await state.catalog.create_invoke_test(rec)


@router.post("/capabilities/{cid}/invoke-test", responses=responses(401, 403, 404, 409, 502))
async def invoke_test(
    cid: str,
    body: InvokeTestIn,
    caller: Annotated[Caller, Depends(require_runtime_client)],
    x_operator: Annotated[str | None, Header()] = None,
) -> InvokeTestOut:
    """真实调用一次能力（测试档）：test invocation 标记强制附加；写级未声明 dry_run 即拒绝；每次留审计。"""
    principal = caller.principal(body.subject)
    cap = await state.catalog.get(cid)
    if cap is None or cap.status != "published" or cap.tenant != principal.tenant:
        raise GatewayError(404, "unknown_capability", "unknown capability")
    write = cap.risk_level != "read"
    op = (x_operator or "")[:256]

    started = time.monotonic()
    if write and not body.dry_run_declared:
        await _audit(InvokeTestRecord(
            id=uuid.uuid4().hex, capability_id=cap.id, tool=cap.name, tenant=principal.tenant,
            actor=principal.sub, operator=op, risk_level=cap.risk_level, dry_run_declared=False,
            status_code=409, ok=False, duration_ms=0.0, error_code="write_dry_run_required",
            output_preview={"denied": "write capability requires explicit dry_run declaration"}, created_at=time.time(),
        ))
        raise GatewayError(409, "write_dry_run_required", "write capabilities require dry_run_declared=true on the test bench")
    if write and not cap.supports_dry_run:
        await _audit(InvokeTestRecord(
            id=uuid.uuid4().hex, capability_id=cap.id, tool=cap.name, tenant=principal.tenant,
            actor=principal.sub, operator=op, risk_level=cap.risk_level, dry_run_declared=True,
            status_code=409, ok=False, duration_ms=0.0, error_code="dry_run_unsupported",
            output_preview={"denied": "capability does not declare supports_dry_run"}, created_at=time.time(),
        ))
        raise GatewayError(409, "dry_run_unsupported", "capability does not declare supports_dry_run")

    agent = AgentRef(BENCH_AGENT_ID, BENCH_AGENT_VERSION, principal.tenant)
    decision = await policy.check(principal, cap, agent, approved=False, taint=[])
    if decision.decision == "deny":
        code = "policy_unavailable" if decision.reason == policy.UNAVAILABLE else "policy_denied"
        await _audit(InvokeTestRecord(
            id=uuid.uuid4().hex, capability_id=cap.id, tool=cap.name, tenant=principal.tenant,
            actor=principal.sub, operator=op, risk_level=cap.risk_level, dry_run_declared=body.dry_run_declared,
            status_code=403, ok=False, duration_ms=0.0, error_code=code,
            output_preview={"denied": "capability denied by policy"}, created_at=time.time(),
        ))
        raise GatewayError(403, code, "capability denied by policy" if code == "policy_denied" else "policy service unavailable")

    cv = await state.catalog.connector_for(cap)
    if cv is None:
        raise GatewayError(502, "no_connector", f"no connector registered for capability '{cap.id}'")
    if cv.health == "down":
        raise GatewayError(503, "connector_down", f"connector '{cv.name}' is down")
    try:
        await connectors.require_compliant_tool(cv, cap.name)
    except GatewayError as e:
        await _audit(InvokeTestRecord(
            id=uuid.uuid4().hex, capability_id=cap.id, tool=cap.name, tenant=principal.tenant,
            actor=principal.sub, operator=op, risk_level=cap.risk_level, dry_run_declared=body.dry_run_declared,
            status_code=e.status, ok=False, duration_ms=0.0, error_code=e.code,
            output_preview={"denied": e.detail[:200]}, created_at=time.time(),
        ))
        raise

    payload = dict(body.arguments)
    if write:  # 测试台只做影响预演：写级一律以 dry_run=true 转发（声明后仍不产生业务写）
        payload["dry_run"] = True
    headers = {
        "X-AI-Act": f"agent:{BENCH_AGENT_ID}@{BENCH_AGENT_VERSION}",
        TEST_HEADER: "1",  # 服务端强制，客户端不可关闭
    }
    if config.keycloak_enabled():
        # 测试台当前只在开发态（无 Keycloak）可用：OBO 换取路径未在此复制，如实拒绝而不是发空令牌
        await _audit(InvokeTestRecord(
            id=uuid.uuid4().hex, capability_id=cap.id, tool=cap.name, tenant=principal.tenant,
            actor=principal.sub, operator=op, risk_level=cap.risk_level, dry_run_declared=body.dry_run_declared,
            status_code=409, ok=False, duration_ms=0.0, error_code="test_bench_dev_only",
            output_preview={"denied": "test bench unavailable when Keycloak is enabled"}, created_at=time.time(),
        ))
        raise GatewayError(409, "test_bench_dev_only", "test bench is only available in dev (no Keycloak) mode")
    headers["X-AI-Dev-Sub"] = principal.sub.split(":", 1)[-1]
    headers[act.HEADER] = act.sign(
        sub=principal.sub, audience=cv.name, agent_id=BENCH_AGENT_ID, agent_version=BENCH_AGENT_VERSION,
        caller=caller.client_id, run_id=None, call_id=None, obo_token=None,
    )
    status_code, output, error_code = 0, None, None
    try:
        async with httpx.AsyncClient(timeout=config.INVOKE_TIMEOUT_S, transport=config.transport) as client:
            if cv.protocol == "mcp":
                try:
                    result = await connectors.mcp_call(client, cv.endpoint, "tools/call", {"name": cap.name, "arguments": payload}, headers)
                except httpx.HTTPStatusError as e:
                    status_code, ok = e.response.status_code, False
                    output = {"error": e.response.text[:500]}
                except ValueError as e:
                    status_code, ok = 400, False
                    output = {"error": str(e)[:500]}
                else:
                    is_error = isinstance(result, dict) and bool(result.get("isError"))
                    output = (result.get("structuredContent") or result.get("content")) if isinstance(result, dict) else result
                    status_code, ok = (400 if is_error else 200), not is_error
            else:
                r = await client.post(f"{cv.endpoint.rstrip('/')}/tools/{cap.name}", json=payload, headers=headers)
                status_code, ok = r.status_code, r.status_code < 400
                try:
                    output = r.json()
                except ValueError:
                    output = {"error": r.text[:500]}
    except (httpx.HTTPError, GatewayError) as e:
        error_code = getattr(e, "code", None) or "connector_unreachable"
        status_code, ok = 502, False
        output = {"error": f"{type(e).__name__}: {e}"[:500]}
        await _audit(InvokeTestRecord(
            id=uuid.uuid4().hex, capability_id=cap.id, tool=cap.name, tenant=principal.tenant,
            actor=principal.sub, operator=op, risk_level=cap.risk_level, dry_run_declared=body.dry_run_declared,
            status_code=status_code, ok=False, duration_ms=round((time.monotonic() - started) * 1000, 3),
            output_preview=_redact(output), error_code=error_code, created_at=time.time(),
        ))
        raise GatewayError(502, "connector_unreachable", f"connector unreachable: {type(e).__name__}") from e

    duration_ms = round((time.monotonic() - started) * 1000, 3)
    preview = _redact(output)
    audit = await _audit(InvokeTestRecord(
        id=uuid.uuid4().hex, capability_id=cap.id, tool=cap.name, tenant=principal.tenant,
        actor=principal.sub, operator=op, risk_level=cap.risk_level, dry_run_declared=body.dry_run_declared,
        status_code=status_code, ok=ok, duration_ms=duration_ms, output_digest=_digest(output),
        output_preview=preview, error_code=error_code, created_at=time.time(),
    ))
    return InvokeTestOut(
        ok=ok, status_code=status_code, output=output, preview=preview,
        duration_ms=duration_ms, audit_id=audit.id, capability_id=cap.id,
    )


@router.get("/capabilities/{cid}/invoke-tests", responses=responses(401, 403, 404))
async def list_invoke_tests(
    cid: str,
    _: Annotated[None, Depends(require_admin_or_service)],
    limit: int = 50,
) -> list[InvokeTestRecord]:
    """某能力的试跑审计（最新在前）；审计只读、append-only。"""
    if await state.catalog.get(cid) is None:
        raise GatewayError(404, "unknown_capability", "unknown capability")
    return await state.catalog.list_invoke_tests(capability_id=cid, limit=limit)
