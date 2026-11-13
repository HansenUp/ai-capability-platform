"""Navigation references only: every read resolves current Runtime authority.

Bookmarks are not operation receipts, approvals, no-effect proof or quality gates.
They contain identifiers only, not credentials, source text or model responses.
"""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from . import builder_sessions as sessions
from . import db
from .auth import Operator, Role, require
from .capability_catalog import CatalogRoute

router = APIRouter(prefix="/builder/sessions", route_class=CatalogRoute)
REFERENCE_FIELDS = {
    "capture": "last_capture_request_id", "dataset": "last_dataset_id", "regression": "last_regression_id",
}


async def remember(sid: str, op: Operator, kind: str, reference: str) -> None:
    if op.role < Role.ADMIN or kind not in REFERENCE_FIELDS:
        raise HTTPException(403, "workflow reference denied")
    value = str(UUID(reference))
    async with db.SessionLocal() as s:
        row = await sessions.owned_session(s, sid, op)
        setattr(row, REFERENCE_FIELDS[kind], value)
        await s.commit()


@router.get("/{sid}/quality/state")
async def read_state(sid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    from . import builder_quality as quality

    await quality.scope(sid, request, op)
    from . import builder_regression_recovery as recovery
    regression_request = await recovery.read(sid, request, op)
    from . import builder_capture_recovery as capture_recovery
    capture_request = await capture_recovery.read(sid, request, op)
    async with db.SessionLocal() as s:
        row = await sessions.owned_session(s, sid, op)
        references = {kind: getattr(row, field) for kind, field in REFERENCE_FIELDS.items()}
    resolved = {}
    for kind, value in references.items():
        if kind == "capture" and capture_request["status"] != "no_request":
            value = capture_request["request_id"]
        if value is None:
            resolved[kind] = {"status": "no_bookmark", "value": None}
            continue
        try:
            if kind == "capture":
                if capture_request["status"] == "verified_current_read":
                    # One current authorized Runtime proof read; do not repeat expensive NLI.
                    result = {key: item for key, item in capture_request["value"].items() if key != "request_binding"}
                    value = capture_request["request_id"]
                elif capture_request["status"] == "unknown":
                    # A newer unresolved original intent must not fall back to an old receipt.
                    resolved[kind] = {"status": "unavailable", "reference_id": capture_request["request_id"], "value": None}
                    continue
                else:
                    result = await quality.receipt(sid, UUID(value), request, op)
            elif kind == "dataset":
                result = await quality.read_dataset(sid, UUID(value), request, op)
            else:
                if (regression_request["status"] == "verified_current_read"
                        and regression_request["value"].get("regression_id") == value):
                    result = regression_request["value"]
                else:
                    result = await quality.read_regression(sid, UUID(value), request, op)
            resolved[kind] = {"status": "verified_current_read", "reference_id": value, "value": result}
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            resolved[kind] = {"status": "unavailable", "reference_id": value, "value": None}
    return {"protocol": "builder-quality-state-v1", "session_id": sid,
            "tenant_id": op.tenant, "user_id": op.user, "references": resolved,
            "regression_request": regression_request, "capture_request": capture_request,
            "bookmark_is_receipt": False, "authorizes_publication": False}
