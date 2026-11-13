"""Signed owner preflight unit transport; actual cold HTTP belongs to fixture.

Uses current Runtime canonical and Console pins, no mocked version tables. The
controlled transport verifies the real process-private packet signature.
"""

import json
import traceback

import builder_descriptor_owner_preflight as owner
import httpx
import pytest

from ai_contract.builder_managed_transport import HEADER, verify_packet
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_profiles as profiles


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "f" * 64)
    selected = profiles.by_version("managed-builder-v25").decision
    calls = []

    def response(request):
        packet = json.loads(request.content)
        assert request.method == "POST" and request.url.path == "/v1/builder/managed-definition"
        assert set(packet) == {"protocol", "session_id", "turn_id", "operator_role"}
        assert packet["protocol"] == "managed-builder-definition-request-v1" and packet["operator_role"] == "ADMIN"
        assert request.headers["Authorization"] == "Bearer synthetic-preflight-alice"
        verify_packet(request.headers[HEADER], packet, tenant="default", subject="human:alice", session_id=packet["session_id"])
        fields = definition.canonical_fields("default", "managed-builder-v25")
        calls.append(packet)
        return {
            "protocol": "managed-builder-definition-response-v1",
            "scope_id": "c" * 64,
            "tenant_id": "default",
            "subject": "human:alice",
            "session_id": packet["session_id"],
            "turn_id": packet["turn_id"],
            "agent_id": fields["agent_id"],
            "version": "managed-builder-v25",
            "decision_policy": selected.POLICY,
            "definition_digest": definition.definition_digest("default", "managed-builder-v25"),
            "harness": "managed-builder",
            "model_alias": "managed-builder-planner",
            "qualification": "NOT_QUALIFIED",
            "executes_actions": False,
            **definition.resource_pins("managed-builder-v25"),
            **definition.native_protocol_pins("managed-builder-v25"),
        }

    return calls, response


def test_actual_current_contract_signed_once_safe_receipt_no_db_or_plan(monkeypatch, setup):
    from console_api import builder_managed_client as client
    from console_api import db

    calls, response = setup

    def forbidden(*args, **kwargs):
        raise AssertionError("Descriptor-only preflight cannot create/read an owned business source or START")

    monkeypatch.setattr(client, "plan", forbidden)
    monkeypatch.setattr(db, "SessionLocal", forbidden)
    monkeypatch.setattr(owner, "_transport", httpx.MockTransport(lambda request: httpx.Response(200, json=response(request))))
    value = owner.preflight("http://127.0.0.1:19001", "synthetic-preflight-alice")
    assert len(calls) == 1 and value["status"] == "verified_current_descriptor"
    assert value["new_sessions"] == value["new_turns"] == value["new_runs"] == value["model_calls"] == 0
    assert value["native_pins"]["native_protocol"] == "builder-staged-native-functions-v9"
    assert value["authorizes_start"] is False and value["executes_actions"] is False
    serialized = json.dumps(value)
    assert "synthetic-preflight-alice" not in serialized and "f" * 64 not in serialized and HEADER not in serialized


@pytest.mark.parametrize(
    "change",
    [
        "native_protocol",
        "native_template_sha256",
        "native_data_encoding",
        "native_compiler_digest",
        "definition_digest",
        "version",
        "decision_policy",
        "planner_manifest_digest",
        "subject",
        "session_id",
        "typed_false",
    ],
)
def test_missing_or_altered_current_binding_is_safe_failure(monkeypatch, setup, change):
    calls, response = setup

    def remote(request):
        value = response(request)
        if change.startswith("native_"):
            value.pop(change)
        elif change == "typed_false":
            value["executes_actions"] = 0
        else:
            value[change] = "wrong"
        return httpx.Response(200, json=value)

    monkeypatch.setattr(owner, "_transport", httpx.MockTransport(remote))
    with pytest.raises(owner.DescriptorPreflightError, match="BUILDER_DESCRIPTOR_PREFLIGHT_BINDING_INVALID"):
        owner.preflight("http://127.0.0.1:19001", "synthetic-preflight-alice")
    assert len(calls) == 1


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:19001",
        "http://foreign.test:19001",
        "http://user:private@127.0.0.1:19001",
        "http://127.0.0.1:19001/path",
        "http://127.0.0.1:19001?query=private",
    ],
)
def test_only_exact_loopback_base_and_fixed_profile(monkeypatch, setup, url):
    calls, _ = setup
    monkeypatch.setattr(owner, "_transport", httpx.MockTransport(lambda request: (_ for _ in ()).throw(AssertionError("No HTTP"))))
    with pytest.raises(owner.DescriptorPreflightError, match="BUILDER_DESCRIPTOR_PREFLIGHT_SCOPE_INVALID"):
        owner.preflight(url, "synthetic-preflight-alice")
    assert calls == []


def test_no_unknown_profile_or_missing_signing_secret(monkeypatch, setup):
    calls, _ = setup
    with pytest.raises(owner.DescriptorPreflightError, match="SCOPE_INVALID"):
        owner.preflight("http://127.0.0.1:19001", "synthetic-preflight-alice", profile="managed-builder-v999")
    monkeypatch.delenv("BUILDER_CONTEXT_PROOF_SECRET")
    with pytest.raises(owner.DescriptorPreflightError, match="EXPECTED_CONTRACT_UNAVAILABLE"):
        owner.preflight("http://127.0.0.1:19001", "synthetic-preflight-alice")
    assert calls == []


def test_remote_exception_and_response_body_cannot_leak_credentials(monkeypatch, setup):
    def remote(request):
        raise RuntimeError("synthetic-preflight-alice " + request.headers[HEADER])

    monkeypatch.setattr(owner, "_transport", httpx.MockTransport(remote))
    credential = "synthetic-preflight-alice"
    with pytest.raises(owner.DescriptorPreflightError) as captured:
        owner.preflight("http://127.0.0.1:19001", credential)
    rendered = "".join(traceback.format_exception(captured.value))
    assert str(captured.value) == "BUILDER_DESCRIPTOR_PREFLIGHT_TRANSPORT_FAILED"
    assert "synthetic-preflight-alice" not in rendered and HEADER not in rendered


def test_canonical_missing_native_pins_is_not_trusted_just_because_digest_matches(monkeypatch, setup):
    calls, _ = setup
    monkeypatch.setattr(definition, "native_protocol_pins", lambda version: {})
    with pytest.raises(owner.DescriptorPreflightError, match="EXPECTED_CONTRACT_INVALID"):
        owner.preflight("http://127.0.0.1:19001", "synthetic-preflight-alice")
    assert calls == []


@pytest.mark.parametrize("status", [302, 403, 503])
def test_non200_is_not_followed_or_exposed(monkeypatch, setup, status):
    calls = []

    def remote(request):
        calls.append(request.url.path)
        return httpx.Response(status, headers={"Location": "http://foreign.invalid/private"}, json={"private": "never expose"})

    monkeypatch.setattr(owner, "_transport", httpx.MockTransport(remote))
    with pytest.raises(owner.DescriptorPreflightError, match="HTTP_FAILED"):
        owner.preflight("http://127.0.0.1:19001", "synthetic-preflight-alice")
    assert calls == ["/v1/builder/managed-definition"]
