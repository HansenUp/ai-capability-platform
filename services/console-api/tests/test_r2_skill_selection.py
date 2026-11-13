"""Skill selection uses per-dependency policy, saved grants and immutable references."""

import json
from copy import deepcopy

import httpx
import pytest
from test_prototype_capability_catalog import OP, USER, catalog  # noqa: F401

from console_api import gateway_client


@pytest.fixture
def skills(catalog):  # noqa: F811 - imported pytest fixture
    client, path, state, reads, _ = catalog
    detail = {
        "name": "ticket-summary",
        "version": "1.0",
        "tenant": "default",
        "status": "listed",
        "manifest_sha256": "b" * 64,
        "manifest": {
            "name": "ticket-summary",
            "version": "1.0",
            "tenant": "default",
            "capabilities": ["cap.ticket.read", "cap.ticket.write"],
            "risk_level": "write_high",
        },
    }
    data = {
        "detail": detail,
        "decision": "require_approval",
        "reason": None,
        "resolve_status": 200,
        "bad_hash": False,
        "revoke": False,
        "failure": False,
    }
    calls = []

    def handler(request):
        calls.append(request)
        if data["failure"]:
            return httpx.Response(503)
        if request.url.path == "/skills":
            return httpx.Response(200, json={"items": [{"name": "ticket-summary", "version": "1.0", "status": "listed"}]})
        if request.url.path == "/authz/check":
            return httpx.Response(200, json={"decision": data["decision"], "reason": data["reason"]})
        if request.url.path == "/skills/resolve":
            return httpx.Response(
                data["resolve_status"],
                json={
                    "lock": [{"name": "ticket-summary", "version": "1.0", "manifest_sha256": ("c" if data["bad_hash"] else "b") * 64}],
                    "risk_level": "write_high",
                },
            )
        value = deepcopy(data["detail"])
        if data["revoke"] and sum(r.url.path == request.url.path for r in calls) > 1:
            value["status"] = "revoked"
        return httpx.Response(200, json=value)

    gateway_client.set_transport_for_tests(httpx.MockTransport(handler))
    yield client, path.replace("capability-catalog", "skill-catalog"), data, calls, state


def read(skills, **kwargs):
    client, path, *_ = skills
    return client.get(path, headers=OP | USER, **kwargs)


def test_verified_dependencies_bind_user_agent_and_saved_scope(skills):
    response = read(skills)
    assert response.status_code == 200
    value = response.json()
    assert value["items"][0]["requires_approval"] is True
    assert value["items"][0]["capabilities"] == ["cap.ticket.read", "cap.ticket.write"]
    assert value["snapshot_guaranteed"] is value["complete"] is False
    assert response.headers["cache-control"] == "no-store"
    calls = skills[3]
    checks = [json.loads(r.content) for r in calls if r.url.path == "/authz/check"]
    assert len(checks) == 2
    assert all(c["agent"] == value["agent_id"] and c["agent_tenant"] == "default" and c["approved"] is False for c in checks)
    assert all(r.headers["authorization"] == "Bearer opaque-user" for r in calls)
    resolved = next(json.loads(r.content) for r in calls if r.url.path == "/skills/resolve")
    assert resolved["tools"] == [] and resolved["discovery_scope"] == ["ticket"]
    assert "submitted_by" not in response.text


@pytest.mark.parametrize("decision", ["deny", "allow"])
def test_policy_controls_selection_each_read(skills, decision):
    skills[2]["decision"] = decision
    response = read(skills)
    assert response.status_code == 200
    assert len(response.json()["items"]) == (0 if decision == "deny" else 1)
    skills[2]["decision"] = "deny"
    assert read(skills).json()["items"] == []


@pytest.mark.parametrize("change,code", [("failure", 502), ("bad_hash", 502), ("revoke", 409)])
def test_unknown_or_revoked_never_selectable(skills, change, code):
    skills[2][change] = True
    assert read(skills).status_code == code


def test_missing_saved_grants_is_ineligible(skills):
    skills[2]["resolve_status"] = 409
    assert read(skills).json()["items"] == []


def test_policy_unavailable_not_empty_success(skills):
    skills[2]["decision"] = "deny"
    skills[2]["reason"] = "policy_unavailable"
    assert read(skills).status_code == 502


@pytest.mark.parametrize("mutate", ["tenant", "manifest", "capabilities"])
def test_manifest_binding_and_bounds(skills, mutate):
    detail = skills[2]["detail"]
    if mutate == "tenant":
        detail["tenant"] = "other"
    elif mutate == "manifest":
        detail["manifest"]["version"] = "wrong"
    else:
        detail["manifest"]["capabilities"] = [str(i) for i in range(51)]
    assert read(skills).status_code == 502


def test_identity_and_query_overrides(skills):
    assert read(skills, params={"tenant": "other"}).status_code == 400
    assert read(skills, params={"limit": 21}).status_code == 422
    assert read(skills, params=[("limit", 1), ("limit", 2)]).status_code == 400
    skills[4]["identity"]["subject"] = "human:bob"
    assert read(skills).status_code == 403
    assert skills[3] == []


def test_route_requires_operator_and_bound_tenant(skills):
    client, path, _, calls, state = skills
    assert client.get(path, headers=OP).status_code == 401
    assert client.get(path, headers=OP | USER | {"X-Console-Role": "USER"}).status_code == 403
    assert client.get(path, headers=OP | USER | {"X-Console-Tenant": "other"}).status_code == 403
    assert calls == []


@pytest.mark.parametrize("field", ["decision", "risk_level"])
def test_malformed_upstream_never_becomes_500(skills, field):
    if field == "decision":
        skills[2]["decision"] = []
    else:
        skills[2]["detail"]["manifest"]["risk_level"] = []
    assert read(skills).status_code == 502


def test_saved_version_change_discards_results(skills, monkeypatch):
    from console_api import capability_catalog

    original = capability_catalog._snapshot
    count = 0

    async def snapshot(*args):
        nonlocal count
        config, digest = await original(*args)
        count += 1
        return config, digest if count == 1 else "changed"

    monkeypatch.setattr(capability_catalog, "_snapshot", snapshot)
    assert read(skills).status_code == 409
