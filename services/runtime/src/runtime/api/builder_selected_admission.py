"""Fresh selected-tool execution admission endpoint; distinct from observation.

The section48 ``/tool-compatibility`` observer keeps returning its fixed-False
eligibility projection; admission lives here so the two contracts never blend.
Rejections carry a stable reason code (``code`` plus a "CODE: " detail prefix).

The 200 receipt is the Runtime-authoritative dispatch receipt (C-SEL-15). Its
``execution_kind`` is the fixed mapping of the purpose the caller states in the
request (``publish_gate|draft_run|formal_run|regression_child``; D1 fix
2026-11-11: never inferred from either side's version tables, so a version that
was never pushed to Runtime can still state its own execution kind).
``dispatch_state`` / ``continuation_available`` remain Runtime-derived
(``none`` / ``False``) plus ``recovery_semantics="readonly_recovery"``, because
this profile has no attempt/Run lease and its recovery is a read-only reconcile.
"""

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from runtime.api.auth import Principal, current_principal
from runtime.api.views import error_code
from runtime.execution import selected_admission_v1


class AdmissionRoute(APIRoute):
    """Admission is a per-identity fresh gate: never cached, code preserved."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                response: Response = await original(request)
            except HTTPException as exc:
                response = JSONResponse(
                    {"detail": exc.detail, "code": error_code(exc.status_code, exc.detail, getattr(exc, "code", None))},
                    status_code=exc.status_code,
                    headers=exc.headers,
                )
            except RequestValidationError:
                # 与 DebugRoute 同口径：私有、脱敏的 422（契约声明 {detail} / {detail, code}，
                # 不放宽为包含 loc/msg 的标准数组）。
                response = JSONResponse({"detail": "invalid selected admission request"}, status_code=422)
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = "Authorization"
            return response

        return handle


from runtime.api.draft_debug import DEBUG_422

router = APIRouter(
    prefix="/v1/builder",
    tags=["Builder selected admission"],
    route_class=AdmissionRoute,
    # AdmissionRoute 把拒绝渲染为 {detail} / {detail, code}（保留稳定码），不是 FastAPI 默认
    # 的 HTTPValidationError 数组；契约需按此声明，否则属性测试因形状不符失败。
    responses={422: DEBUG_422},
)


@router.post("/selected-admission")
async def admit(body: dict[str, Any], principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    return await selected_admission_v1.admit(body, principal)
