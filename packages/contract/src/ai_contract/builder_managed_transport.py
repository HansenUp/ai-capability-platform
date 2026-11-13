"""Purpose-separated server packets bound by the existing short-lived proof.

These proofs authenticate Console/Runtime origin, not a user's permission.
Every receiver must independently verify its current human and owned target.
"""
from __future__ import annotations

from .builder_context_transport import HEADER, make_context_header, verify_context_header

ADMISSION_PROTOCOL = "managed-builder-start-v1"
TOOL_PROTOCOL = "managed-builder-tool-dispatch-v1"


def admission_payload(run_id: str, binding: dict) -> dict:
    return {"protocol": ADMISSION_PROTOCOL, "run_id": run_id, "binding": binding}


def tool_payload(body: dict, *, session_id: str, turn_id: str, operator_role: str) -> dict:
    return {"protocol": TOOL_PROTOCOL, "session_id": session_id, "turn_id": turn_id,
            "operator_role": operator_role, "body": body}


def sign_packet(packet: dict, *, tenant: str, subject: str, session_id: str) -> str:
    return make_context_header(packet, tenant=tenant, subject=subject, session_id=session_id)


def verify_packet(value: str | None, packet: dict, *, tenant: str, subject: str, session_id: str) -> dict:
    claims = verify_context_header(value, packet, tenant=tenant, subject=subject)
    if claims["session_id"] != session_id:
        raise ValueError("Managed Builder proof scope invalid")
    return claims


__all__ = ["HEADER", "ADMISSION_PROTOCOL", "TOOL_PROTOCOL", "admission_payload", "tool_payload",
           "sign_packet", "verify_packet"]
