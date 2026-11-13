"""Console 侧**唯一**的 Runtime 拒绝透传出口。

B2 已连续四次修同一类缺陷（`selected-p0/b2-deny-code-fix.md`、
`selected-p0/b2-console-proxy-code-fix.md`、`selected-p1/b2-quality-409-code-fix.md`、
`selected-p1/b2-r4-residuals-and-unified-relay.md`）：每个 Console 入口各自实现一遍
"状态码白名单 + `{detail, code}` 透传 + 兜底文案"，每新增一条产品路径就再丢一次
原因码。本模块把它们收敛成一个出口，供 ``builder_quality`` /
``builder_execution_preflight_v1`` / ``draft_debug_proxy`` 及未来入口统一调用。

规则（不在任何调用点重写）：
- **可归因**：状态码在调用方白名单内保持原样，白名单外归一为 502（语义不变：
  上游已拒绝，Console 不得把它变成成功）；``{detail, code}`` **原样**透传。
  ``code`` 缺失时可由 ``detail`` 的 ``"CODE: "`` 前缀还原（与 Runtime
  ``runtime.api.views.error_code`` 同构），**绝不编造**。
- **不可归因**（超长、非 JSON、形状不符）：调用方走 ``unavailable()``——502
  ``UNAVAILABLE`` 且说明不可核验，不返回空壳冒充"没有拒绝"。
- 需要保留状态码但上游没给原因码的入口（如 draft-debug 的 ``{detail}`` 口径）
  显式传 ``status_only=True``：状态码原样、正文不含 ``code``，同样不编造。

本模块无状态、无 IO（除解析给定 ``httpx.Response``），不改任何业务行。
"""
from __future__ import annotations

import re
from collections.abc import Callable, Coroutine
from typing import Any

import httpx
from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from .capability_catalog import CatalogRoute

PROTOCOL = "runtime-denial-relay-v1"
UNAVAILABLE = "UNAVAILABLE"
# Runtime 拒绝的合法状态码；白名单外（含 500/418）归一为 502。
PASSTHROUGH = frozenset({400, 401, 403, 404, 409, 422, 502, 503})
MAX_BYTES = 64 * 1024
MAX_DETAIL = 512
_CODE = re.compile(r"[A-Z][A-Z0-9_]{1,63}")
_PREFIX = re.compile(r"^([A-Z][A-Z0-9_]{1,63}): ")


class Denial(HTTPException):
    """Runtime 拒绝/不可用：保留状态码、说明与原因码 ``code``。

    刻意不改变 ``HTTPException`` 语义（既有 ``except HTTPException`` 仍能捕获），
    只是额外携带 ``code``。用 ``DenialRoute`` 渲染时 ``code`` 不会像裸
    ``HTTPException`` 那样被 ``CatalogRoute`` 展平掉。
    """

    def __init__(self, status_code: int, detail: str, code: str | None = None) -> None:
        super().__init__(status_code, detail)
        self.code = code


def payload(denial: Denial) -> dict[str, Any]:
    """拒绝响应体：``{detail}`` 恒在；``code`` 只在确实有原因码时出现。"""
    body: dict[str, Any] = {"detail": denial.detail}
    if denial.code is not None:
        body["code"] = denial.code
    return body


def render(denial: Denial) -> JSONResponse:
    """渲染为 ``{detail, code}``；no-store/Vary 由路由类统一补齐。"""
    return JSONResponse(payload(denial), status_code=denial.status_code)


def unavailable(message: str, *, status_code: int = 502) -> Denial:
    """Console 侧不可核验出口：显式 ``UNAVAILABLE``，不猜测上游原因。"""
    return Denial(status_code, UNAVAILABLE + ": " + message, UNAVAILABLE)


def relay(
    response: httpx.Response,
    *,
    statuses: frozenset[int] = PASSTHROUGH,
    max_bytes: int = MAX_BYTES,
    derive_from_detail: bool = True,
    allow_detail_only: bool = False,
    status_only: bool = False,
    fallback_detail: str = "Runtime request refused; inspect the authoritative receipt",
) -> Denial | None:
    """把一次 Runtime 拒绝响应规约为 ``Denial``；形状不可归因时返回 ``None``。

    调用方拿到 ``None`` 必须显式走 ``unavailable()``（fail-closed、可核验），
    不能返回 ``None``/空列表冒充"没有拒绝"。
    """
    status = response.status_code if response.status_code in statuses else 502
    if len(response.content) > max_bytes:
        return Denial(status, fallback_detail, None) if status_only else None
    try:
        body = response.json()
    except (ValueError, UnicodeDecodeError):
        return Denial(status, fallback_detail, None) if status_only else None
    if type(body) is not dict:
        return Denial(status, fallback_detail, None) if status_only else None
    detail = body.get("detail")
    if type(detail) is not str or not detail.strip() or len(detail) > MAX_DETAIL:
        return Denial(status, fallback_detail, None) if status_only else None
    code = body.get("code")
    if type(code) is not str or _CODE.fullmatch(code) is None:
        code = None
        if derive_from_detail:
            match = _PREFIX.match(detail)
            code = match.group(1) if match else None
    if code is not None:
        return Denial(status, detail, code)
    if allow_detail_only:
        return Denial(status, detail, None)
    return Denial(status, fallback_detail, None) if status_only else None


VARY = "Authorization, X-AI-User-Token, X-Console-User, X-Console-Tenant, X-Console-Role"


class DenialRoute(CatalogRoute):
    """``CatalogRoute`` 的 no-store/Vary 语义 + ``Denial`` 的 ``{detail, code}`` 渲染。

    ``CatalogRoute`` 自己就把 ``HTTPException``（含 ``Denial``）展平成 ``{detail}``，
    所以这里直接从 ``APIRoute`` 取原始 handler 再补同样的三件套（拒绝体 / 校验错误 /
    no-store+Vary），只在 ``Denial`` 分支保留 ``code``。普通 ``HTTPException`` 仍按原
    口径展平，既有错误体语义不变。
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Any]]:
        original = APIRoute.get_route_handler(self)

        async def handle(request: Request) -> Any:
            try:
                response: Any = await original(request)
            except Denial as denial:
                response = render(denial)
            except HTTPException as exc:
                response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
            except RequestValidationError:
                response = JSONResponse({"detail": "invalid catalog query"}, status_code=422)
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = VARY
            return response

        return handle
