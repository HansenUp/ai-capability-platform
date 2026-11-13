"""Pure validation for a *new* Run consuming a private confirmation result.

Not registered or routed. The authenticated bridge must obtain a fresh Console
observation under the current human and verify its existing transport proof.
Self hashes alone are never origin proof or execution permission.
"""
from __future__ import annotations

import hashlib
import json
import re

PROTOCOL = "builder-confirmation-observation-v1"
KEYS = {"protocol", "tenant_id", "user_id", "session_id", "turn_id", "parent_run_id", "action_id",
        "payload_digest", "candidate_digest", "agent_id", "version", "state", "saved_revision",
        "authorizes_actions", "executes_actions", "requires_resource_reauthorization", "observation_digest"}
BINDINGS = ("tenant_id", "user_id", "session_id", "turn_id", "parent_run_id", "action_id",
            "payload_digest", "candidate_digest", "agent_id", "version")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def consume(value: dict, *, expected: dict, new_run_id: str, origin_verified: bool) -> dict:
    """Validate an internal, transport-authenticated observation against binding.

    origin_verified is supplied by the server bridge, never an HTTP/model field.
    Caller must bind expected to the new Run's immutable original input and must
    independently reauthorize any subsequent action; this function does neither.
    """
    def require(condition):
        if not condition:
            raise ValueError("Original human confirmation cannot be consumed")
    require(origin_verified is True)
    require(type(value) is dict and set(value) == KEYS and type(expected) is dict and set(expected) == set(BINDINGS))
    require(all(type(expected[k]) is str and expected[k] and value[k] == expected[k] for k in BINDINGS))
    require(all(re.fullmatch(r"[a-f0-9]{64}", expected[k]) for k in ("payload_digest", "candidate_digest")))
    require(type(new_run_id) is str and re.fullmatch(r"run_[a-f0-9]{20,32}", new_run_id) is not None)
    require(re.fullmatch(r"run_[a-f0-9]{20,32}", expected["parent_run_id"]) is not None)
    require(new_run_id != expected["parent_run_id"])
    require(value["protocol"] == PROTOCOL and value["state"] == "completed")
    require(value["authorizes_actions"] is False and value["executes_actions"] is False
            and value["requires_resource_reauthorization"] is True)
    require(type(value["saved_revision"]) is int and value["saved_revision"] > 0)
    require(value["observation_digest"] == digest({k: v for k, v in value.items() if k != "observation_digest"}))
    return {"protocol": "builder-confirmation-result-consumed-v1", "run_id": new_run_id,
            "parent_run_id": expected["parent_run_id"], "action_id": expected["action_id"],
            "observation_digest": value["observation_digest"], "saved_revision": value["saved_revision"],
            "same_run_resume": False, "authorizes_actions": False, "executes_actions": False}


def consume_signed_response(value: dict, *, proof: str, expected: dict, current_run_id: str, operator_role: str) -> dict:
    """Verify actual response origin against the child's immutable binding.

    The protected Runtime bridge supplies expected from its original RunInput.
    No HTTP/model origin_verified field is accepted here.
    """
    from ai_contract.builder_managed_transport import verify_packet

    if (type(expected) is not dict or set(expected) != set(BINDINGS)
            or any(type(expected[k]) is not str or not expected[k] for k in BINDINGS)):
        raise ValueError("Immutable confirmation binding unavailable")
    fields = {"protocol", "purpose", "direction", "session_id", "turn_id", "operator_role", "binding", "observation"}
    if (type(value) is not dict or set(value) != fields
            or value["protocol"] != "builder-confirmation-bridge-response-v1"
            or value["purpose"] != "confirmation-observation" or value["direction"] != "response"
            or value["session_id"] != expected["session_id"] or value["turn_id"] != expected["turn_id"]
            or operator_role not in {"ADMIN", "TENANT_ADMIN", "PLATFORM_ADMIN"}
            or value["operator_role"] != operator_role):
        raise ValueError("Confirmation response scope invalid")
    body = {"child_run_id": current_run_id, **{k: expected[k] for k in (
        "parent_run_id", "action_id", "payload_digest", "candidate_digest", "agent_id", "version")}}
    if value["binding"] != body:
        raise ValueError("Confirmation child Run binding invalid")
    verify_packet(proof, value, tenant=expected["tenant_id"], subject="human:" + expected["user_id"],
                  session_id=expected["session_id"])
    return consume(value["observation"], expected=expected, new_run_id=current_run_id, origin_verified=True)
