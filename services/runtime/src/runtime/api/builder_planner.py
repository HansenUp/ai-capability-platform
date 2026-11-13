"""Verified-human planning endpoint; output is never an execution permission."""
import hashlib
import json
import os

from fastapi import APIRouter, Depends, HTTPException, Request

from ai_contract.builder_context_transport import HEADER, ContextProofUnavailable, verify_context_header
from runtime.api import auth, workbench
from runtime.api.auth import Principal, current_principal
from runtime.api.draft_debug import DebugRoute, DEBUG_422
from runtime.execution import builder_planner as planner
from runtime.execution.builder_failure import FailureCode, RejectedPlanEvidence
from runtime.execution.builder_local_diagnostics import verified_request_scope

router = APIRouter(prefix="/v1/builder", tags=["Builder planning"], route_class=DebugRoute, responses={422: DEBUG_422})


def failure_detail(exc, body, scope, principal, claims):
    """Bind only validated, non-executable rejection metadata to this request."""
    native_codes = {
        "RAG_GENERATIVE_TIMEOUT": "BUILDER_INFERENCE_TIMEOUT",
        "RAG_GENERATIVE_CANCELLED": "BUILDER_INFERENCE_CANCELLED",
        "RAG_GENERATIVE_MODEL_INVALID": "BUILDER_MODEL_UNAVAILABLE",
        "RAG_GENERATIVE_MODEL_UNAVAILABLE": "BUILDER_MODEL_UNAVAILABLE",
    }
    source_code = getattr(exc, "code", FailureCode.UNAVAILABLE)
    if isinstance(source_code, str):
        source_code = native_codes.get(source_code, source_code)
    try:
        code = FailureCode(source_code)
    except (TypeError, ValueError):
        code = FailureCode.UNAVAILABLE
    detail = {"code": code.value, "message": "No reliable local proposal produced; no action executed"}
    value = getattr(exc, "failure_evidence", None)
    if not isinstance(value, dict):
        return detail
    if value.get("confirmable") is not False or value.get("executes_actions") is not False:
        return detail
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
        if len(encoded.encode()) > 8192:
            return detail
        rejected = RejectedPlanEvidence.model_validate_json(encoded)
        digest = hashlib.sha256(planner.canonical(body.model_dump(mode="json"), max_bytes=32768).encode()).hexdigest()
        if rejected.input_digest != digest or rejected.code != code:
            return detail
    except (TypeError, ValueError, RecursionError):
        return detail
    detail["failure_evidence"] = {"protocol": "builder-rejected-plan-response-v1",
        "scope_id": scope, "tenant_id": principal.tenant_id, "subject": principal.subject,
        "context_origin": "console_signed_snapshot" if claims else "caller_input_no_catalog",
        "context_session_id": claims["session_id"] if claims else None,
        "rejected": rejected.model_dump(mode="json")}
    return detail


@router.post("/plan")
async def plan(body: planner.PlanInput, request: Request, principal: Principal = Depends(current_principal)):
    scope = workbench.user_scope(principal)
    # Ordinary signed user JWTs can carry azp -> app:<client> attribution.
    # That is not permission for an arbitrary acting Agent or service subject.
    if (not principal.subject.startswith("human:") or (principal.actor is not None and
            (not isinstance(principal.client_id, str) or not principal.client_id or principal.actor != f"app:{principal.client_id}"))):
        raise HTTPException(403, "Builder planning requires the current terminal human")
    if os.environ.get("RUNTIME_BUILDER_PLANNER") != "1" or auth.settings.runtime_env != "dev" or not auth.settings.auth_required:
        raise HTTPException(503, "Builder planning profile is disabled")
    claims = None
    if body.capabilities is not None:
        try:
            claims = verify_context_header(request.headers.get(HEADER), body.model_dump(mode="json"),
                                            tenant=principal.tenant_id, subject=principal.subject)
        except ContextProofUnavailable as exc:
            raise HTTPException(503, "Builder observation proof service is not configured") from exc
        except ValueError as exc:
            raise HTTPException(403, "Builder observation proof is invalid") from exc
    try:
        sensitive = tuple(request.headers.get(name) for name in (
            "authorization", "x-ai-user-token", HEADER) if request.headers.get(name))
        with verified_request_scope(tenant_id=principal.tenant_id, subject=principal.subject,
                                    scope_id=scope, credentials=sensitive):
            result = await planner.complete(body)
    except (ValueError, OSError) as exc:
        raise HTTPException(503, failure_detail(exc, body, scope, principal, claims)) from exc
    return {"protocol": planner.PROTOCOL, **result["plan"], "evidence": {**result["evidence"],
            "scope_id": scope, "tenant_id": principal.tenant_id, "subject": principal.subject,
            "actor": principal.actor, "client_id": principal.client_id,
            "context_origin": "console_signed_snapshot" if claims else "caller_input_no_catalog",
            "context_session_id": claims["session_id"] if claims else None}}
