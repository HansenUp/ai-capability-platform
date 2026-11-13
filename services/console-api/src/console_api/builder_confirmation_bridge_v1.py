"""Purpose-separated signed, current-human confirmation observation callback.

No Run creation or save/confirmation capability. Runtime must bind the child
request to its immutable RunInput before dispatching through ToolBroker.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai_contract.builder_context_transport import ContextProofUnavailable
from ai_contract.builder_managed_transport import HEADER, sign_packet, verify_packet

from . import builder_confirmation_observation_v1 as observation
from .auth import Operator, Role, require
from .capability_catalog import CatalogRoute

REQUEST_PROTOCOL = "builder-confirmation-bridge-request-v1"
RESPONSE_PROTOCOL = "builder-confirmation-bridge-response-v1"
PURPOSE = "confirmation-observation"
router = APIRouter(prefix="/builder/sessions", route_class=CatalogRoute, tags=["Private confirmation observation"])


class ObservationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    child_run_id: str = Field(pattern=r"^run_[a-f0-9]{20,32}$")
    parent_run_id: str = Field(pattern=r"^run_[a-f0-9]{20,32}$")
    action_id: str = Field(min_length=1, max_length=64)
    payload_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    candidate_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    agent_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def distinct_run(self):
        if self.child_run_id == self.parent_run_id:
            raise ValueError("Confirmation consumption requires an explicit new Run")
        return self


def request_packet(sid: str, tid: str, body: ObservationRequest, *, operator_role: str) -> dict:
    return {"protocol": REQUEST_PROTOCOL, "purpose": PURPOSE, "direction": "request",
            "session_id": sid, "turn_id": tid, "operator_role": operator_role, "body": body.model_dump(mode="json")}


@router.post("/{sid}/confirmation-observation/{tid}")
async def read_observation(sid: str, tid: str, body: ObservationRequest, request: Request, response: Response,
                           op: Operator = Depends(require(Role.ADMIN))):
    response.headers["Cache-Control"] = "no-store"
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if request.query_params or len(request.headers.getlist(HEADER)) != 1:
        raise HTTPException(400, "Ambiguous confirmation observation packet")
    try:
        verify_packet(request.headers.get(HEADER), request_packet(sid, tid, body, operator_role=op.role.name), tenant=op.tenant,
                      subject="human:" + op.user, session_id=sid)
    except ContextProofUnavailable:
        raise HTTPException(503, "Confirmation proof source unavailable") from None
    except ValueError:
        raise HTTPException(403, "Confirmation origin proof invalid") from None
    value = await observation.observe(sid, body.action_id, tid, request=request, op=op,
        expected_payload_digest=body.payload_digest, expected_parent_run_id=body.parent_run_id)
    if any(value.get(key) != getattr(body, key) for key in ("candidate_digest", "agent_id", "version")):
        raise HTTPException(409, "Confirmation target or candidate changed")
    result = {"protocol": RESPONSE_PROTOCOL, "purpose": PURPOSE, "direction": "response",
              "session_id": sid, "turn_id": tid, "operator_role": op.role.name,
              "binding": body.model_dump(mode="json"), "observation": value}
    try:
        response.headers[HEADER] = sign_packet(result, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
    except ContextProofUnavailable:
        raise HTTPException(503, "Confirmation proof source unavailable") from None
    return result
