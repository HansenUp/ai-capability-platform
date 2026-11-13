"""Actual signed Runtime descriptor -> unchanged strict Console plan parser.

The only transport adapter relays HTTP to the real ASGI Runtime client. Positive
checks stop at the next Console-owned DB boundary: no Run or model is started.
Missing-pin cases must reject BEFORE that boundary. No version table/parser is
mocked, and no private C input or output is used.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy

import httpx
import pytest
from test_builder_managed_runs_api import environment as environment

from console_api import builder_managed_client as console_client
from console_api.auth import Operator, Role
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_profiles as profiles


class ReachedOwnedConsoleSource(Exception):
    """Positive handshake passed and reached the next, deliberately blocked step."""


def exercise(environment, monkeypatch, version, *, drop=None, downgrade=False):
    runtime_client, _, tenant, credentials, sid, tid, drive_calls = environment
    selected = profiles.by_version(version).decision
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", selected.POLICY)
    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME", "1")
    monkeypatch.setenv("BUILDER_MANAGED_MAX_WALL_SECONDS", "1800")
    monkeypatch.setattr(console_client.catalog.runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:19001")
    received, database_boundaries, rpc_paths = [], [], []

    def next_owned_database_step():
        database_boundaries.append(True)
        raise ReachedOwnedConsoleSource()

    monkeypatch.setattr(console_client.db, "SessionLocal", next_owned_database_step)

    def relay(request):
        rpc_paths.append(request.url.path)
        assert request.url.path == "/v1/builder/managed-definition", "No managed-runs dispatch is allowed"
        import json

        response = runtime_client.post(request.url.path, json=json.loads(request.content), headers=dict(request.headers))
        assert response.status_code == 200, response.text
        value = response.json()
        assert value["version"] == version and value["decision_policy"] == selected.POLICY
        assert value["tenant_id"] == tenant and value["subject"] == "human:alice"
        assert value["session_id"] == sid and value["turn_id"] == tid
        assert value["definition_digest"] == definition.definition_digest(tenant, version)
        native_profiles = console_client.native_proof.PROFILES
        if version in native_profiles:
            expected = selected.native_protocol_pins()
            assert len(expected) == 4
            assert {key: value.get(key) for key in expected} == expected
            canonical = definition.canonical_fields(tenant, version)["config"]["managed_builder"]
            assert {key: canonical.get(key) for key in expected} == expected
        else:
            assert not (set(value) & set(console_client.native_proof.NATIVE_PINS))
        received.append(deepcopy(value))
        # Only an explicit adversarial response mutation, never a parser patch.
        if drop is not None:
            if drop == "all":
                for key in console_client.native_proof.NATIVE_PINS:
                    value.pop(key)
            else:
                value.pop(drop)
        if downgrade:
            value["native_protocol"] = "builder-staged-native-functions-v8"
        return httpx.Response(200, json=value)

    monkeypatch.setattr(console_client, "_transport", httpx.MockTransport(relay))
    op = Operator(user="alice", tenant=tenant, role=Role.ADMIN)
    token = credentials["Authorization"][len("Bearer ") :]
    if drop is None and not downgrade:
        with pytest.raises(ReachedOwnedConsoleSource):
            asyncio.run(
                console_client.plan(
                    sid, tid, {"message": "Public synthetic draft", "history": [], "baseline": None, "capabilities": None}, None, token, op
                )
            )
        assert database_boundaries == [True]
    else:
        with pytest.raises(ValueError):
            asyncio.run(
                console_client.plan(
                    sid, tid, {"message": "Public synthetic draft", "history": [], "baseline": None, "capabilities": None}, None, token, op
                )
            )
        assert database_boundaries == []
    assert len(received) == 1 and rpc_paths == ["/v1/builder/managed-definition"]
    assert not drive_calls
    return received[0]


@pytest.mark.parametrize(
    "version", ["managed-builder-v25", "managed-builder-v24", "managed-builder-v22", "managed-builder-v21", "managed-builder-v1"]
)
def test_actual_descriptor_reaches_strict_console_handshake_and_preserves_legacy(environment, monkeypatch, version):
    exercise(environment, monkeypatch, version)


@pytest.mark.parametrize("drop", ["native_protocol", "native_template_sha256", "native_data_encoding", "native_compiler_digest", "all"])
def test_actual_descriptor_missing_pin_rejects_before_console_db_or_run(environment, monkeypatch, drop):
    exercise(environment, monkeypatch, "managed-builder-v25", drop=drop)


def test_actual_descriptor_old_native_protocol_cannot_downgrade_v25(environment, monkeypatch):
    exercise(environment, monkeypatch, "managed-builder-v25", downgrade=True)
