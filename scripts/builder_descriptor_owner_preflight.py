"""Fixture-owner-only cold signed descriptor check; no admission or model.

Called inside the fixture process using its existing signing environment. No
public route, CLI credential argument, user content or secret output is added.
"""

from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from ai_contract.builder_managed_transport import HEADER, sign_packet

_transport = None
PROFILE = "managed-builder-v25"
MAX_RESPONSE_BYTES = 262144


class DescriptorPreflightError(RuntimeError):
    """Fixed safe failure code, never a remote response/exception message."""


def fail(code):
    raise DescriptorPreflightError(code) from None


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def expected_definition(tenant, profile):
    """Independently require Console's current pins inside Runtime canonical config.

    Only source/manifest identities are read. No asset verifier, compiler process,
    tokenizer, model, database or publication is invoked.
    """
    from console_api import builder_managed_client as client
    from console_api import builder_managed_native_proof as native
    from runtime.execution import builder_managed_definition as definition

    fields = definition.canonical_fields(tenant, profile)
    registered = native.PROFILES[profile]
    bound = fields.get("config", {}).get("managed_builder", {})
    expected = {
        "decision_policy": registered["policy"],
        "tool_catalog_version": registered["catalog_version"],
        "tool_catalog_digest": registered["catalog_digest"],
        "execution_choice_version": registered["choice_version"],
        "execution_choice_contract_digest": registered["choice_digest"],
        **registered["pins"],
    }
    if any(bound.get(k) != value for k, value in expected.items()):
        fail("BUILDER_DESCRIPTOR_PREFLIGHT_EXPECTED_CONTRACT_INVALID")
    resources = client.bound_resource(
        {"agent_version": profile, "planning_policy": registered["policy"], **{key: bound.get(key) for key in client._RESOURCE_FIELDS}}
    )
    if resources is None or fields.get("version") != profile or fields.get("tenant_id") != tenant:
        fail("BUILDER_DESCRIPTOR_PREFLIGHT_EXPECTED_CONTRACT_INVALID")
    return {
        "definition_digest": hashlib.sha256(canonical(fields)).hexdigest(),
        "resources": resources,
        "native": dict(registered["pins"]),
        "policy": registered["policy"],
        "catalog_version": registered["catalog_version"],
        "catalog_digest": registered["catalog_digest"],
        "choice_version": registered["choice_version"],
        "choice_digest": registered["choice_digest"],
        "agent_id": fields["agent_id"],
    }


def preflight(runtime_base, alice_token, *, tenant="default", profile="managed-builder-v25"):
    """Exactly one signed HTTP descriptor read with current fixture human JWT.

    The only supported profile is fixed25. Returned fields are allowlisted safe
    metadata; the JWT, HMAC header, remote body and static System are never output.
    Failure is a fixed safe code, and never authorizes START or a retry.
    """
    if type(runtime_base) is not str:
        fail("BUILDER_DESCRIPTOR_PREFLIGHT_SCOPE_INVALID")
    try:
        parsed = urlsplit(runtime_base)
        valid_base = (
            type(runtime_base) is str
            and parsed.scheme == "http"
            and parsed.hostname == "127.0.0.1"
            and parsed.port is not None
            and 1 <= parsed.port <= 65535
            and parsed.path in {"", "/"}
            and not parsed.username
            and not parsed.password
            and not parsed.query
            and not parsed.fragment
        )
    except (TypeError, ValueError):
        valid_base = False
    if not valid_base or profile != PROFILE or type(tenant) is not str or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", tenant) is None:
        fail("BUILDER_DESCRIPTOR_PREFLIGHT_SCOPE_INVALID")
    if type(alice_token) is not str or not alice_token or len(alice_token) > 16384 or any(ord(c) < 32 for c in alice_token):
        fail("BUILDER_DESCRIPTOR_PREFLIGHT_CREDENTIAL_UNAVAILABLE")
    try:
        expected = expected_definition(tenant, profile)
        sid, tid = uuid4().hex + uuid4().hex, uuid4().hex
        packet = {"protocol": "managed-builder-definition-request-v1", "session_id": sid, "turn_id": tid, "operator_role": "ADMIN"}
        proof = sign_packet(packet, tenant=tenant, subject="human:alice", session_id=sid)
    except DescriptorPreflightError:
        raise
    except Exception:
        fail("BUILDER_DESCRIPTOR_PREFLIGHT_EXPECTED_CONTRACT_UNAVAILABLE")
    try:
        with httpx.Client(timeout=httpx.Timeout(15, connect=5), transport=_transport, follow_redirects=False, trust_env=False) as client:
            response = client.post(
                runtime_base.rstrip("/") + "/v1/builder/managed-definition",
                headers={"Authorization": "Bearer " + alice_token, HEADER: proof},
                json=packet,
            )
    except Exception:
        fail("BUILDER_DESCRIPTOR_PREFLIGHT_TRANSPORT_FAILED")
    if response.status_code != 200:
        fail("BUILDER_DESCRIPTOR_PREFLIGHT_HTTP_FAILED")
    if len(response.content) > MAX_RESPONSE_BYTES:
        fail("BUILDER_DESCRIPTOR_PREFLIGHT_RESPONSE_OVERSIZE")
    try:
        value = response.json()
        if type(value) is not dict:
            raise ValueError("shape")
        fixed = {
            "protocol": "managed-builder-definition-response-v1",
            "tenant_id": tenant,
            "subject": "human:alice",
            "session_id": sid,
            "turn_id": tid,
            "version": profile,
            "decision_policy": expected["policy"],
            "definition_digest": expected["definition_digest"],
            "agent_id": expected["agent_id"],
            "harness": "managed-builder",
            "model_alias": "managed-builder-planner",
            "qualification": "NOT_QUALIFIED",
            "executes_actions": False,
            **expected["resources"],
            **expected["native"],
        }
        # Canonical comparison protects false/0 and other typed JSON aliases.
        if any(canonical(value.get(k)) != canonical(want) for k, want in fixed.items()):
            raise ValueError("binding")
        if type(value.get("scope_id")) is not str or re.fullmatch(r"[a-f0-9]{64}", value["scope_id"]) is None:
            raise ValueError("scope")
        from console_api import builder_managed_native_proof as native

        native.pins({k: value.get(k) for k in expected["native"]}, profile)
    except Exception:
        fail("BUILDER_DESCRIPTOR_PREFLIGHT_BINDING_INVALID")
    return {
        "protocol": "builder-owner-descriptor-preflight-v1",
        "status": "verified_current_descriptor",
        "http_status": 200,
        "tenant_id": tenant,
        "subject": "human:alice",
        "managed_version": profile,
        "planning_policy": expected["policy"],
        "definition_digest": expected["definition_digest"],
        "resource_pins": expected["resources"],
        "native_pins": expected["native"],
        "canonical_tool_catalog_version": expected["catalog_version"],
        "canonical_tool_catalog_digest": expected["catalog_digest"],
        "canonical_execution_choice_version": expected["choice_version"],
        "canonical_execution_choice_contract_digest": expected["choice_digest"],
        "canonical_pins_origin": "independently-checked-source-definition-not-extra-http-fields",
        "request_digest": hashlib.sha256(canonical(packet)).hexdigest(),
        "response_sha256": hashlib.sha256(response.content).hexdigest(),
        "signed_descriptor_requests": 1,
        "new_sessions": 0,
        "new_turns": 0,
        "new_runs": 0,
        "row_counts_origin": "descriptor-only-request-contract-not-a-db-sample",
        "model_calls": 0,
        "authorizes_start": False,
        "executes_actions": False,
    }
