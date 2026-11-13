"""Original request persistence and new-tab recovery; no model or NLI."""
from functools import partial
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request
from test_builder_quality import quality_flow

from console_api import builder_quality as quality
from console_api import builder_regression_recovery as recovery
from console_api.auth import Operator, Role


@pytest.fixture
def flow(c, monkeypatch):
    headers, sid, did, rid, _, writes = quality_flow(c, monkeypatch)
    op = Operator("alice", headers["X-Console-Tenant"], Role.ADMIN)
    request = Request({"type": "http", "query_string": b"", "headers": [
        (key.lower().encode(), value.encode()) for key, value in headers.items()]})
    body = {"request_id": str(uuid4()), "dataset_id": did, "expected_config_digest": "d" * 64,
            "consent": True, "agent_id": "target", "agent_version": "1"}
    receipt = {"regression_id": rid, "status": "EXECUTING", "binding": {
        "agent_id": "target", "agent_version": "1", "owner": "human:alice", "tenant_id": op.tenant,
        "dataset_id": did, "config_digest": "d" * 64}}
    def invoke(fn, *args):
        return c.portal.call(partial(fn, *args))
    return headers, sid, op, request, body, receipt, invoke, writes


def reserve(flow):
    _, sid, op, request, body, _, invoke, _ = flow
    invoke(recovery.reserve, sid, body, request, op)


def test_timeout_persists_before_post_new_tab_recovers_without_repost(c, monkeypatch, flow):
    headers, sid, _, _, body, receipt, _, _ = flow
    calls = []
    def remote(req):
        calls.append(req.method)
        if req.method == "POST":
            raise httpx.ReadTimeout("synthetic", request=req)
        if req.url.path.endswith("compatibility"):
            return httpx.Response(200, json={"compatible": True, "status": "ready", "config_digest": "d"*64,
                "dataset_id": body["dataset_id"], "agent_id": "target", "agent_version": "1"})
        if "/datasets/" in req.url.path:
            return httpx.Response(200, json={"dataset_id": body["dataset_id"], "agent_id": "target", "owner": "human:alice"})
        return httpx.Response(200, json=receipt)
    monkeypatch.setattr(quality, "_transport", httpx.MockTransport(remote))
    payload = {key: value for key, value in body.items() if key not in {"agent_id", "agent_version"}}
    url = f"/builder/sessions/{sid}/quality"
    assert c.post(url + "/regressions", headers=headers, json=payload).status_code == 502
    assert c.post(url + "/regressions", headers=headers, json=payload).status_code == 409
    # A new browser has no request UUID or sessionStorage; only owned session URL.
    result = c.get(url + "/state", headers=headers)
    assert result.status_code == 200, result.text
    ref = result.json()["regression_request"]
    assert ref["status"] == "verified_current_read" and ref["request_id"] == body["request_id"]
    assert ref["original_request"] == body and ref["can_start_new"] is False
    assert ref["no_effect"] is False and ref["authorizes_publication"] is False
    assert calls.count("POST") == 1


@pytest.mark.parametrize("status", [404, 502, 503])
def test_unknown_never_clears_reference_or_allows_new_request(monkeypatch, flow, status):
    _, sid, op, request, body, _, invoke, _ = flow
    reserve(flow)
    async def refused(*args, **kwargs):
        raise HTTPException(status, "synthetic")
    monkeypatch.setattr(quality, "call", refused)
    result = invoke(recovery.read, sid, request, op)
    assert result["status"] == "unknown" and result["value"] is None
    assert result["request_id"] == body["request_id"] and not result["can_start_new"]
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.reserve, sid, body | {"request_id": str(uuid4())}, request, op)
    assert exc.value.status_code == 409


@pytest.mark.parametrize("status", [401, 403])
def test_runtime_revocation_not_empty_recovery(monkeypatch, flow, status):
    _, sid, op, request, _, _, invoke, _ = flow
    reserve(flow)
    async def refused(*args, **kwargs):
        raise HTTPException(status, "synthetic")
    monkeypatch.setattr(quality, "call", refused)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.read, sid, request, op)
    assert exc.value.status_code == status


@pytest.mark.parametrize("key,value", [("owner", "human:bob"), ("tenant_id", "foreign"),
    ("agent_id", "foreign"), ("agent_version", "2"), ("dataset_id", str(uuid4())), ("config_digest", "e"*64)])
def test_receipt_binding_mismatch_cannot_unlock(flow, key, value):
    _, sid, op, request, body, receipt, invoke, _ = flow
    reserve(flow)
    receipt["binding"][key] = value
    with pytest.raises(HTTPException):
        invoke(recovery.resolve, sid, body["request_id"], receipt, request, op)
    assert invoke(recovery.snapshot, sid, request, op)[3][recovery.FIELDS[3]] is None


def test_only_resolved_settled_reference_allows_new_explicit_uuid(flow, monkeypatch):
    _, sid, op, request, body, receipt, invoke, _ = flow
    reserve(flow)
    invoke(recovery.resolve, sid, body["request_id"], receipt, request, op)
    with pytest.raises(HTTPException):
        invoke(recovery.reserve, sid, body, request, op)
    new = body | {"request_id": str(uuid4())}
    receipt["status"] = "COMPLETED"
    async def remote(*args, **kwargs):
        return receipt
    monkeypatch.setattr(quality, "call", remote)
    invoke(recovery.reserve, sid, new, request, op)
    invoke(recovery.resolve, sid, body["request_id"], receipt, request, op)
    ref = invoke(recovery.snapshot, sid, request, op)[3]
    assert ref[recovery.FIELDS[0]] == new["request_id"] and ref[recovery.FIELDS[3]] is None


@pytest.mark.parametrize("user,tenant", [("bob", None), ("alice", "foreign")])
def test_other_identity_cannot_read_reference(flow, user, tenant):
    _, sid, op, request, _, _, invoke, _ = flow
    reserve(flow)
    other = Operator(user, tenant or op.tenant, Role.ADMIN)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.read, sid, request, other)
    assert exc.value.status_code == 404


def test_late_identity_revocation_cannot_resolve(monkeypatch, flow):
    _, sid, op, request, body, receipt, invoke, _ = flow
    reserve(flow)
    count = []
    async def identity(*args):
        count.append(1)
        if len(count) == 2:
            raise HTTPException(403, "revoked")
    monkeypatch.setattr(quality, "_identity", identity)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.resolve, sid, body["request_id"], receipt, request, op)
    assert exc.value.status_code == 403


def test_timeout_is_bounded_and_keeps_unknown(monkeypatch, flow):
    _, sid, op, request, body, _, invoke, _ = flow
    reserve(flow)
    async def slow(*args, **kwargs):
        raise TimeoutError
    monkeypatch.setattr(quality, "call", slow)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.read, sid, request, op)
    assert exc.value.status_code == 503
    assert invoke(recovery.snapshot, sid, request, op)[3][recovery.FIELDS[0]] == body["request_id"]


def test_no_reference_no_runtime_calls(monkeypatch, flow):
    _, sid, op, request, _, _, invoke, _ = flow
    async def forbidden(*args, **kwargs):
        raise AssertionError("no request to recover")
    monkeypatch.setattr(quality, "call", forbidden)
    assert invoke(recovery.read, sid, request, op)["status"] == "no_request"


def test_slow_source_wall_deadline_keeps_reference(monkeypatch, flow):
    import asyncio
    _, sid, op, request, body, _, invoke, _ = flow
    reserve(flow)
    async def slow(*args, **kwargs):
        for _ in range(1000):
            await asyncio.sleep(.001)  # progress does not renew the total wall deadline
    monkeypatch.setattr(quality, "call", slow)
    monkeypatch.setattr(recovery, "WALL_SECONDS", .02)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.read, sid, request, op)
    assert exc.value.status_code == 503
    assert invoke(recovery.snapshot, sid, request, op)[3][recovery.FIELDS[0]] == body["request_id"]


def test_late_target_move_before_cas_never_registers(monkeypatch, flow):
    from sqlalchemy import update
    _, sid, op, request, body, _, invoke, _ = flow
    original, count = recovery.snapshot, []
    async def moving(*args):
        value = await original(*args)
        count.append(1)
        if len(count) == 2:
            async with recovery.db.SessionLocal() as session:
                await session.execute(update(recovery.db.BuilderSession).where(
                    recovery.db.BuilderSession.id == sid).values(agent_id="moved"))
                await session.commit()
        return value
    monkeypatch.setattr(recovery, "snapshot", moving)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.reserve, sid, body, request, op)
    assert exc.value.status_code == 409
    assert invoke(original, sid, request, op)[3][recovery.FIELDS[0]] is None


def test_newer_reference_between_source_read_and_resolve_is_not_verified(monkeypatch, flow):
    from sqlalchemy import update
    _, sid, op, request, body, receipt, invoke, _ = flow
    reserve(flow)
    async def changing(*args, **kwargs):
        other = body | {"request_id": str(uuid4())}
        async with recovery.db.SessionLocal() as session:
            await session.execute(update(recovery.db.BuilderSession).where(
                recovery.db.BuilderSession.id == sid).values(last_regression_request_id=other["request_id"],
                last_regression_request_digest=recovery.digest(other), last_regression_request_body=other))
            await session.commit()
        return receipt
    monkeypatch.setattr(quality, "call", changing)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.read, sid, request, op)
    assert exc.value.status_code == 409


@pytest.mark.parametrize("mode", ["content", "uuid"])
def test_unknown_cannot_be_overwritten_even_with_changed_content(flow, mode):
    _, sid, op, request, body, _, invoke, _ = flow
    reserve(flow)
    replacement = body | ({"dataset_id": str(uuid4())} if mode == "content" else {"request_id": str(uuid4())})
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.reserve, sid, replacement, request, op)
    assert exc.value.status_code == 409
    assert invoke(recovery.snapshot, sid, request, op)[3][recovery.FIELDS[2]] == body


@pytest.mark.parametrize("status", ["EXECUTING", "UNKNOWN", "future"])
def test_received_but_unsettled_original_still_blocks_new_post(flow, monkeypatch, status):
    _, sid, op, request, body, receipt, invoke, _ = flow
    reserve(flow)
    receipt["status"] = status
    invoke(recovery.resolve, sid, body["request_id"], receipt, request, op)
    async def remote(*args, **kwargs):
        return receipt
    monkeypatch.setattr(quality, "call", remote)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.reserve, sid, body | {"request_id": str(uuid4())}, request, op)
    assert exc.value.status_code == 409


def test_registration_identity_wall_timeout_is_fixed_503(monkeypatch, flow):
    import asyncio
    _, sid, op, request, body, _, invoke, _ = flow
    async def slow_identity(*args):
        await asyncio.Event().wait()
    monkeypatch.setattr(quality, "_identity", slow_identity)
    monkeypatch.setattr(recovery, "WALL_SECONDS", .02)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.reserve, sid, body, request, op)
    assert exc.value.status_code == 503


@pytest.mark.parametrize("query", [b"actor=bob", b"session_id=foreign", b"action=x&action=y"])
def test_scope_override_never_recovers(flow, query):
    _, sid, op, request, _, _, invoke, _ = flow
    reserve(flow)
    altered = Request(dict(request.scope) | {"query_string": query})
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.read, sid, altered, op)
    assert exc.value.status_code == 400


def test_extra_original_request_data_is_rejected_before_storage(flow):
    _, sid, op, request, body, _, invoke, _ = flow
    with pytest.raises(HTTPException):
        invoke(recovery.reserve, sid, body | {"headers": {}}, request, op)
    assert invoke(recovery.snapshot, sid, request, op)[3][recovery.FIELDS[0]] is None
