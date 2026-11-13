"""Actual JWT HTTP boundary and strict gateway observations; no native/Run."""

from copy import deepcopy

import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from test_auth import idp  # noqa: F401

from runtime.api.auth import current_principal
from runtime.execution import builder_tool_compatibility_v1 as compat


@pytest.fixture
def boundary(idp, monkeypatch):  # noqa: F811
    body = {
        "profile": compat.PROFILE,
        "agent_id": "not-registered-target",
        "version": "1",
        "payload": {"system_prompt": "public", "model_alias": "default-chat", "harness": "mock", "config": {"tools": []}},
    }
    state = {"calls": [], "catalog_calls": 0, "decision": "allow", "drift": False, "missing": False, "unavailable": False}

    async def gateway(method, path, *, user_token, **kwargs):
        state["calls"].append((method, path, user_token, kwargs))
        if state["unavailable"]:
            raise httpx.ConnectError("controlled unavailable")
        if path == "/capabilities":
            state["catalog_calls"] += 1
            names = kwargs["params"]["names"].split(",")
            specs = [
                {
                    "name": name,
                    "description": "read-only synthetic",
                    "input_schema": {
                        "type": "object",
                        "properties": {"id": {"type": "integer" if state["drift"] and state["catalog_calls"] == 2 else "string"}},
                    },
                    "capability_id": "cap." + name,
                    "risk_level": "read",
                    "data_class": "public",
                    "tenant": "test",
                    "system": "synthetic",
                }
                for name in names
            ]
            return httpx.Response(
                200, json={"subject": "human:alice", "agent": body["agent_id"], "tools": [] if state["missing"] else specs}
            )
        assert path == "/authz/check"
        assert kwargs["json"]["approved"] is False and kwargs["json"]["taint"] == []
        return httpx.Response(200, json={"decision": state["decision"], "reason": state.get("reason")})

    monkeypatch.setattr(compat.gateway_client, "request", gateway)
    app = FastAPI()

    @app.post("/v1/builder/tool-compatibility")
    async def inspect(body: dict, principal=Depends(current_principal)):
        return await compat.inspect(body, principal)

    with TestClient(app) as client:
        yield client, body, state, {"Authorization": "Bearer " + idp.token({"sub": "alice", "tenant": "test"})}


@pytest.mark.parametrize(
    "mode,tools,status,support",
    [
        ("none", [], "not_applicable", "supported_configuration"),
        ("inherit", None, "not_checked", "unsupported"),
        ("selected", ["ticket.get"], "verified_current_read", "unsupported"),
    ],
)
def test_modes_keep_original_declaration_and_do_not_authorize_execution(boundary, mode, tools, status, support):
    client, body, state, headers = boundary
    if tools is None:
        body["payload"]["config"].pop("tools")
    else:
        body["payload"]["config"]["tools"] = tools
    before = deepcopy(body)
    response = client.post("/v1/builder/tool-compatibility", json=body, headers=headers)
    assert response.status_code == 200, response.text
    value = response.json()
    assert body == before and value["tool_mode"] == mode
    assert value["current_authorization"]["status"] == status
    assert value["configuration_support"]["status"] == support
    assert all(value[key] is False for key in ("authorizes_actions", "quality_eligible", "executes_actions", "snapshot_guaranteed"))
    # C批C2：selected 模式 = 1 次目录派生读 + 既有 catalog/decision 双读（2+2）。
    assert len(state["calls"]) == (5 if mode == "selected" else 0)
    assert "input_schema" not in response.text and "synthetic" not in response.text


@pytest.mark.parametrize(
    "change,expected",
    [("missing", 403), ("drift", 409), ("unavailable", 502), ("deny", 403), ("require_approval", 403), ("policy_unavailable", 502)],
)
def test_current_revocation_schema_drift_and_unknown_are_not_fallback_authorization(boundary, change, expected):
    client, body, state, headers = boundary
    body["payload"]["config"]["tools"] = ["ticket.get"]
    if change in {"missing", "drift", "unavailable"}:
        state[change] = True
    elif change == "policy_unavailable":
        state.update(decision="deny", reason="policy_unavailable")
    else:
        state["decision"] = change
    response = client.post("/v1/builder/tool-compatibility", json=body, headers=headers)
    assert response.status_code == expected, response.text


def test_previous_observation_digest_is_scoped_and_stale_is_rejected(boundary):
    client, body, _, headers = boundary
    value = client.post("/v1/builder/tool-compatibility", json=body, headers=headers).json()
    body["expected_catalog_digest"] = value["catalog_digest"]
    assert client.post("/v1/builder/tool-compatibility", json=body, headers=headers).status_code == 200
    body["payload"]["system_prompt"] = "changed public prompt"
    assert client.post("/v1/builder/tool-compatibility", json=body, headers=headers).status_code == 409


@pytest.mark.parametrize("tools", [None, "ticket.get", ["ticket.get", "ticket.get"], [1], ["ticket.get,echo"]])
def test_invalid_tool_shape_never_normalizes_to_none(boundary, tools):
    client, body, _, headers = boundary
    body["payload"]["config"]["tools"] = tools
    assert client.post("/v1/builder/tool-compatibility", json=body, headers=headers).status_code == 422


def test_rag_profile_is_not_claimed_incompatible_or_eligible_by_tool_only_observer(boundary):
    client, body, _, headers = boundary
    body["payload"]["config"]["synthetic_rag"] = {"document_id": "not-evaluated-here"}
    value = client.post("/v1/builder/tool-compatibility", json=body, headers=headers).json()
    assert value["configuration_support"] == {"status": "not_checked", "reason_codes": ["RAG_EXECUTION_PROFILE_NOT_EVALUATED"]}


def test_unverified_token_and_scope_override_rejected(boundary):
    client, body, _, headers = boundary
    assert client.post("/v1/builder/tool-compatibility", json=body, headers={"Authorization": "Bearer invalid"}).status_code == 401
    body["tenant_id"] = "other"
    assert client.post("/v1/builder/tool-compatibility", json=body, headers=headers).status_code == 422
