"""Changed Skill save guard; no model, grant or DB writes."""

import copy
from functools import partial

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request

from console_api import builder_skill_save as guard
from console_api.auth import Operator, Role


@pytest.fixture
def setup(monkeypatch):
    op = Operator("alice", "default", Role.ADMIN)
    request = Request(
        {"type": "http", "method": "POST", "path": "/", "headers": [(b"x-ai-user-token", b"current-human")], "query_string": b""}
    )
    baseline = {"config": {"tools": ["ticket.search", "ticket.get"]}, "revision": 1}
    draft = {
        "config": {
            "tools": ["ticket.search", "ticket.get"],
            "skills": [{"name": "ticket-summary", "version": "1.0.0"}],
            "opaque": {"keep": None},
        }
    }
    calls = []

    async def identity(token, who):
        assert token == "current-human" and who == op  # noqa: S105 - synthetic test identity

    async def source(sid, who, base):
        assert sid == "session" and who == op and base == baseline
        return "actual-agent", "1", 3, "pending"

    manifest = {
        "tenant": "default",
        "name": "ticket-summary",
        "version": "1.0.0",
        "status": "listed",
        "manifest_sha256": "a" * 64,
        "manifest": {
            "tenant": "default",
            "name": "ticket-summary",
            "version": "1.0.0",
            "capabilities": ["cap.ticket.search", "cap.ticket.get"],
            "risk_level": "read",
        },
    }
    state = {"status": 200, "decision": "allow", "changed": False, "bad_lock": False}

    async def remote(method, path, **kwargs):
        assert kwargs["user_token"] == "current-human"  # noqa: S105 - synthetic test identity
        calls.append((method, path, copy.deepcopy(kwargs)))
        if state["status"] != 200:
            return httpx.Response(state["status"], json={})
        if method == "GET":
            result = copy.deepcopy(manifest)
            if state["changed"] and sum(p.startswith("/skills/ticket") for _, p, _ in calls) > 1:
                result["manifest_sha256"] = "b" * 64
            return httpx.Response(200, json=result)
        body = kwargs["json"]
        if path == "/authz/check":
            assert body["agent"] == "actual-agent" and body["agent_tenant"] == "default" and body["agent_version"] == "1"
            return httpx.Response(200, json={"decision": state["decision"]})
        assert path == "/skills/resolve"
        assert body["tools"] == draft["config"]["tools"] and body["discovery_scope"] == []
        return httpx.Response(
            200,
            json={
                "lock": [{"name": "ticket-summary", "version": "1.0.0", "manifest_sha256": ("b" if state["bad_lock"] else "a") * 64}],
                "risk_level": "read",
            },
        )

    monkeypatch.setattr(guard.capability_catalog, "_identity", identity)
    monkeypatch.setattr(guard, "_source", source)
    monkeypatch.setattr(guard.gateway_client, "request", remote)
    return op, request, baseline, draft, calls, state


def run(c, setup):
    op, request, baseline, draft, _, _ = setup
    return c.portal.call(partial(guard.validate_change, "session", draft, baseline, request, op))


def test_verified_current_refs_proposed_tools_no_mutation(c, setup):
    before = copy.deepcopy(setup[3])
    run(c, setup)
    assert setup[3] == before
    assert len(setup[4]) == 5


@pytest.mark.parametrize("status", [401, 403, 404, 409, 500])
def test_upstream_fail_closed(c, setup, status):
    setup[5]["status"] = status
    with pytest.raises(HTTPException) as exc:
        run(c, setup)
    assert exc.value.status_code == (status if status in {401, 403} else 409 if status in {404, 409} else 503)


@pytest.mark.parametrize("change", ["changed", "bad_lock"])
def test_manifest_or_lock_changed(c, setup, change):
    setup[5][change] = True
    with pytest.raises(HTTPException) as exc:
        run(c, setup)
    assert exc.value.status_code == 409


@pytest.mark.parametrize(
    "key,value", [("synthetic_rag", {}), ("local_generation", {}), ("skills", [{"name": "a", "version": "1", "injected": True}])]
)
def test_incompatible_or_malformed_rejected(c, setup, key, value):
    setup[3]["config"][key] = value
    with pytest.raises(HTTPException):
        run(c, setup)
    assert not setup[4]


@pytest.mark.parametrize("skills", [[], None])
def test_remove_needs_no_remote(c, setup, skills):
    setup[3]["config"]["skills"] = skills
    run(c, setup)
    assert not setup[4]


def test_unchanged_no_remote(c, setup):
    setup[2]["config"]["skills"] = copy.deepcopy(setup[3]["config"]["skills"])
    run(c, setup)
    assert not setup[4]


def test_denied_dependency(c, setup):
    setup[5]["decision"] = "deny"
    with pytest.raises(HTTPException) as exc:
        run(c, setup)
    assert exc.value.status_code == 409
    assert not any(path == "/skills/resolve" for _, path, _ in setup[4])


def test_whole_wall_timeout(c, setup, monkeypatch):
    import asyncio

    async def slow(*args):
        await asyncio.sleep(1)

    monkeypatch.setattr(guard.capability_catalog, "_identity", slow)
    monkeypatch.setattr(guard, "WALL_SECONDS", 0.01)
    with pytest.raises(HTTPException) as exc:
        run(c, setup)
    assert exc.value.status_code == 503


def test_source_changed_after_verification(c, setup, monkeypatch):
    seen = 0

    async def source(*args):
        nonlocal seen
        seen += 1
        return "actual-agent", "1", 3 if seen == 1 else 4, "pending"

    monkeypatch.setattr(guard, "_source", source)
    with pytest.raises(HTTPException) as exc:
        run(c, setup)
    assert exc.value.status_code == 409


@pytest.mark.parametrize("value", [{}, "", False, 0])
def test_falsey_wrong_type_not_removal(c, setup, value):
    setup[3]["config"]["skills"] = value
    with pytest.raises(HTTPException):
        run(c, setup)
    assert not setup[4]


def test_inherited_opaque_ref_preserved(c, setup):
    opaque = {"name": "ticket-summary", "version": "1.0.0", "legacy": {"nullable": None}}
    setup[2]["config"]["skills"] = [copy.deepcopy(opaque), {"name": "removed", "version": "1"}]
    setup[3]["config"]["skills"] = [copy.deepcopy(opaque)]
    before = copy.deepcopy(setup[3])
    run(c, setup)
    assert setup[3] == before
    body = next(kwargs["json"] for _, path, kwargs in setup[4] if path == "/skills/resolve")
    assert body["skills"] == [{"name": "ticket-summary", "version": "1.0.0"}]


@pytest.mark.parametrize("key", ["synthetic_rag", "local_generation"])
def test_present_null_pipeline_incompatible(c, setup, key):
    setup[3]["config"][key] = None
    with pytest.raises(HTTPException):
        run(c, setup)
    assert not setup[4]


def test_real_owned_source_baseline_and_revision(c, monkeypatch):
    from test_builder_rag_candidates import setup as candidate_setup

    headers, sid, _, _, _ = candidate_setup(c, monkeypatch)
    op = Operator('alice', headers['X-Console-Tenant'], Role.ADMIN)
    original = c.portal.call(partial(guard._source, sid, op, None))
    async def advance():
        async with guard.db.SessionLocal() as session:
            row = await guard.builder_sessions.owned_session(session, sid, op)
            row.revision += 1
            await session.commit()
    c.portal.call(advance)
    current = c.portal.call(partial(guard._source, sid, op, None))
    assert original[:2] == current[:2] and current[2] == original[2] + 1
    with pytest.raises(HTTPException) as exc:
        c.portal.call(partial(guard._source, sid, op, {'revision': 99}))
    assert exc.value.status_code == 409
    with pytest.raises(HTTPException) as exc:
        c.portal.call(partial(guard._source, sid, Operator('bob', op.tenant, Role.ADMIN), None))
    assert exc.value.status_code == 404
