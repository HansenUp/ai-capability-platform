"""Installed navigation-only recovery route; no external service or NLI."""

from functools import partial
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request
from test_builder_quality import setup

from console_api.auth import Operator, Role


@pytest.fixture
def staged(c, monkeypatch):
    from console_api import builder_quality as mod
    headers, sid, _ = setup(c, monkeypatch)
    op = Operator("alice", headers["X-Console-Tenant"], Role.ADMIN)
    rid, request_id = str(uuid4()), uuid4()
    called = []

    async def identity(*args):
        called.append("identity")

    monkeypatch.setattr(mod, "_identity", identity)

    def reply(req):
        called.append((req.method, req.url.path))
        return httpx.Response(
            200,
            json={
                "regression_id": rid,
                "status": "COMPLETED",
                "binding": {"agent_id": "target", "agent_version": "1", "tenant_id": op.tenant, "owner": "human:alice"},
            },
        )

    monkeypatch.setattr(mod, "_transport", httpx.MockTransport(reply))
    request = Request({"type": "http", "query_string": b"", "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]})

    def invoke():
        return c.portal.call(partial(mod.regression_receipt, sid, request_id, request, op))

    async def bookmark():
        async with mod.db.SessionLocal() as session:
            row = await mod.sessions.owned_session(session, sid, op)
            return row.last_regression_id

    return mod, rid, called, invoke, lambda: c.portal.call(bookmark)


def test_verified_original_receipt_remembers_only_navigation(c, staged):
    mod, rid, calls, invoke, bookmark = staged
    assert bookmark() is None
    result = invoke()
    assert result["regression_id"] == rid and bookmark() == rid
    assert calls.count("identity") >= 2
    assert len([v for v in calls if isinstance(v, tuple)]) == 1
    assert all(v[0] == "GET" for v in calls if isinstance(v, tuple))
    assert invoke() == result and bookmark() == rid


def test_late_identity_revoke_never_remembers(c, staged, monkeypatch):
    mod, _, calls, invoke, bookmark = staged

    async def identity(*args):
        calls.append("identity")
        if calls.count("identity") == 2:
            raise HTTPException(403, "revoked")

    monkeypatch.setattr(mod, "_identity", identity)
    with pytest.raises(HTTPException) as exc:
        invoke()
    assert exc.value.status_code == 403 and bookmark() is None


def test_late_target_difference_never_remembers(c, staged, monkeypatch):
    mod, _, _, invoke, bookmark = staged
    original, count = mod.scope, []

    async def scope(*args):
        token, agent, version = await original(*args)
        count.append(True)
        return token, "other" if len(count) == 2 else agent, version

    monkeypatch.setattr(mod, "scope", scope)
    with pytest.raises(HTTPException) as exc:
        invoke()
    assert exc.value.status_code == 409 and bookmark() is None


@pytest.mark.parametrize("mode", ["foreign", "bad_id", "unavailable"])
def test_unverified_receipt_does_not_write_bookmark(c, staged, monkeypatch, mode):
    mod, _, _, invoke, bookmark = staged

    # Keep a valid current tenant except the explicit foreign-target case.
    async def call(*args, **kwargs):
        if mode == "unavailable":
            raise HTTPException(503, "unavailable")
        return {
            "regression_id": "notUUID" if mode == "bad_id" else str(uuid4()),
            "binding": {
                "agent_id": "other" if mode == "foreign" else "target",
                "agent_version": "1",
                "tenant_id": mod._test_tenant,
                "owner": "human:alice",
            },
        }

    # Identity's owned scope yields tenant without reading any credentials.
    original = mod.scope

    async def scope(*args):
        result = await original(*args)
        mod._test_tenant = args[2].tenant
        return result

    monkeypatch.setattr(mod, "scope", scope)
    monkeypatch.setattr(mod, "call", call)
    with pytest.raises(HTTPException):
        invoke()
    assert bookmark() is None
