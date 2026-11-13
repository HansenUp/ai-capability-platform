"""Original capture navigation intent; no real HTTP/model/NLI."""

from functools import partial
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request

from console_api import builder_capture_recovery as recovery
from console_api import builder_quality as quality
from console_api.auth import Operator, Role


def body_and_receipt():
    body = {
        "request_id": str(uuid4()),
        "run_id": "formal-run",
        "fields": ["input", "output"],
        "expected_last_seq": 3,
        "preview_digest": "a" * 64,
        "consent": True,
        "agent_id": "target",
        "agent_version": "1",
    }
    run = {
        "run_id": body["run_id"],
        "state": "completed",
        "last_seq": 3,
        "agent_id": "target",
        "agent_version": "1",
        "subject": "human:alice",
    }
    receipt = {
        "capture_id": str(uuid4()),
        "agent_id": "target",
        "source_run_id": body["run_id"],
        "preview_digest": "a" * 64,
        "source_digest": "d" * 64,
        "input": "public",
        "expected_output": "public",
        "request_binding": {
            "protocol": "quality-capture-request-binding-v1",
            "request_id": body["request_id"],
            "request_digest": recovery.digest(recovery.wire(body)),
            "tenant_id": "tenant",
            "subject": "human:alice",
            "agent_id": "target",
            "agent_version": "1",
            "source_run_id": body["run_id"],
            "source_last_seq": 3,
            "fields": ["input", "output"],
        },
    }
    return body, receipt, run


def test_strict_actual_request_proof_and_source():
    body, value, run = body_and_receipt()
    assert recovery.validate_receipt(value, body, run, Operator("alice", "tenant", Role.ADMIN)) == value["capture_id"]
    assert set(body) == recovery.BODY_KEYS and set(recovery.wire(body)) == recovery.WIRE_KEYS
    assert all(key not in body for key in ["token", "input", "answer", "message"])


@pytest.mark.parametrize(
    "key,value",
    [
        ("request_id", str(uuid4())),
        ("request_digest", "b" * 64),
        ("tenant_id", "foreign"),
        ("subject", "human:bob"),
        ("agent_id", "foreign"),
        ("agent_version", "2"),
        ("source_run_id", "other"),
        ("source_last_seq", 4),
        ("source_last_seq", True),
        ("fields", ["input"]),
        ("protocol", "legacy"),
    ],
)
def test_proof_cannot_unlock_another_request(key, value):
    body, receipt, run = body_and_receipt()
    receipt["request_binding"][key] = value
    with pytest.raises(HTTPException):
        recovery.validate_receipt(receipt, body, run, Operator("alice", "tenant", Role.ADMIN))


@pytest.mark.parametrize(
    "which,key,value",
    [
        ("receipt", "preview_digest", "e" * 64),
        ("receipt", "capture_id", "bad"),
        ("receipt", "source_digest", None),
        ("receipt", "agent_id", "other"),
        ("run", "last_seq", 4),
        ("run", "state", "working"),
        ("run", "subject", "human:bob"),
        ("run", "agent_version", "2"),
    ],
)
def test_outer_receipt_and_live_run_remain_bound(which, key, value):
    body, receipt, run = body_and_receipt()
    (receipt if which == "receipt" else run)[key] = value
    with pytest.raises(HTTPException):
        recovery.validate_receipt(receipt, body, run, Operator("alice", "tenant", Role.ADMIN))


@pytest.mark.parametrize(
    "change",
    [
        {"token": "private"},
        {"fields": ["output", "input"]},
        {"expected_last_seq": True},
        {"consent": 1},
        {"consent": False},
        {"message": "private"},
    ],
)
def test_durable_body_is_strict_metadata_only(change):
    body, _, _ = body_and_receipt()
    with pytest.raises(HTTPException):
        recovery.valid_body(body | change)


@pytest.fixture
def flow(c, monkeypatch):
    body, receipt, run = body_and_receipt()
    headers = {
        "X-Console-User": "alice",
        "X-Console-Tenant": "capture-" + uuid4().hex,
        "X-Console-Role": "ADMIN",
        "X-AI-User-Token": "synthetic",
    }
    op = Operator("alice", headers["X-Console-Tenant"], Role.ADMIN)
    receipt["request_binding"]["tenant_id"] = op.tenant

    async def identity(*_):
        return "human:alice"

    monkeypatch.setattr(quality, "_identity", identity)
    sid = c.post("/builder/sessions", headers=headers, json={"agent_id": "target", "version": "1"}).json()["session"]["id"]
    request = Request({"type": "http", "query_string": b"", "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]})
    calls = []

    def remote(req):
        calls.append((req.method, req.url.path, dict(req.url.params)))
        if req.url.path == "/v1/runs/formal-run":
            return httpx.Response(200, json=run)
        return httpx.Response(200, json=receipt)

    monkeypatch.setattr(quality, "_transport", httpx.MockTransport(remote))

    def invoke(fn, *args):
        return c.portal.call(partial(fn, *args))

    return headers, sid, op, request, body, receipt, run, calls, invoke


def test_unknown_post_commits_ref_before_rpc_and_original_uuid_recovers(c, monkeypatch, flow):
    h, sid, op, request, body, value, run, calls, invoke = flow

    def remote(req):
        calls.append((req.method, req.url.path, dict(req.url.params)))
        if req.url.path == "/v1/runs/formal-run":
            return httpx.Response(200, json=run)
        if req.method == "POST":
            raise httpx.ReadTimeout("synthetic lost response", request=req)
        return httpx.Response(200, json=value)

    monkeypatch.setattr(quality, "_transport", httpx.MockTransport(remote))
    url = f"/builder/sessions/{sid}/quality"
    assert c.post(url + "/captures", headers=h, json=recovery.wire(body)).status_code == 502
    assert c.post(url + "/captures", headers=h, json=recovery.wire(body)).status_code == 409
    assert c.post(url + "/captures", headers=h, json=recovery.wire(body) | {"request_id": str(uuid4())}).status_code == 409
    state = c.get(url + "/state", headers=h)  # A new tab knows only the owned session URL.
    assert state.status_code == 200, state.text
    envelope = state.json()
    ref = envelope["capture_request"]
    assert envelope["references"]["capture"]["status"] == "verified_current_read"
    assert "request_binding" not in envelope["references"]["capture"]["value"]
    assert "request_binding" in ref["value"]
    assert sum("/captures/by-request/" in path for _, path, _ in calls) == 1
    assert ref["status"] == "verified_current_read" and ref["original_request"] == body
    assert ref["request_id"] == body["request_id"] and ref["can_start_new"] is True
    assert ref["no_effect"] is False and ref["authorizes_publication"] is False
    assert sum(method == "POST" for method, _, _ in calls) == 1
    assert all(params.get("include_request_binding") == "true" for _, path, params in calls if "/captures" in path)


@pytest.mark.parametrize("status", [404, 502, 503])
def test_unknown_and_404_preserve_lock(monkeypatch, flow, status):
    _, sid, op, request, body, _, _, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)

    async def unknown(*_args, **_kwargs):
        raise HTTPException(status, "synthetic")

    monkeypatch.setattr(quality, "call", unknown)
    value = invoke(recovery.read, sid, request, op)
    assert value["status"] == "unknown" and not value["can_start_new"] and value["no_effect"] is False
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.reserve, sid, body | {"request_id": str(uuid4())}, request, op)
    assert exc.value.status_code == 409


@pytest.mark.parametrize("status", [401, 403])
def test_revocation_is_not_unknown_success(monkeypatch, flow, status):
    _, sid, op, request, body, _, _, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)

    async def denied(*_args, **_kwargs):
        raise HTTPException(status, "synthetic")

    monkeypatch.setattr(quality, "call", denied)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.read, sid, request, op)
    assert exc.value.status_code == status


def test_only_current_exact_resolved_receipt_permits_new_uuid(flow):
    _, sid, op, request, body, value, _, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)
    invoke(recovery.resolve, sid, body["request_id"], value, request, op)
    fresh = body | {"request_id": str(uuid4())}
    invoke(recovery.reserve, sid, fresh, request, op)
    assert invoke(recovery.resolve, sid, body["request_id"], value, request, op) is False
    snapshot = invoke(recovery.snapshot, sid, request, op)[3]
    assert snapshot[recovery.FIELDS[0]] == fresh["request_id"] and snapshot[recovery.FIELDS[3]] is None


def test_late_target_move_before_final_cas_cannot_reserve(monkeypatch, flow):
    from sqlalchemy import update

    _, sid, op, request, body, _, _, _, invoke = flow
    original, calls = recovery.snapshot, []

    async def moving(*args):
        value = await original(*args)
        calls.append(1)
        if len(calls) == 2:
            async with recovery.db.SessionLocal() as session:
                await session.execute(
                    update(recovery.db.BuilderSession).where(recovery.db.BuilderSession.id == sid).values(agent_id="moved")
                )
                await session.commit()
        return value

    monkeypatch.setattr(recovery, "snapshot", moving)
    with pytest.raises(HTTPException):
        invoke(recovery.reserve, sid, body, request, op)


def test_deadline_keeps_original_request(monkeypatch, flow):
    import asyncio

    _, sid, op, request, body, _, _, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)

    async def slow(*_args, **_kwargs):
        await asyncio.sleep(0.5)

    monkeypatch.setattr(quality, "call", slow)
    monkeypatch.setattr(recovery, "READ_WALL_SECONDS", 0.01)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.read, sid, request, op)
    assert exc.value.status_code == 503
    assert invoke(recovery.snapshot, sid, request, op)[3][recovery.FIELDS[0]] == body["request_id"]


def test_legacy_history_receipt_never_creates_new_intent(c, flow):
    h, sid, op, request, body, _, _, calls, invoke = flow
    assert invoke(recovery.read, sid, request, op)["status"] == "no_request"
    response = c.get(f"/builder/sessions/{sid}/quality/captures/by-request/{body['request_id']}", headers=h)
    assert response.status_code == 200 and "request_binding" not in response.json()
    assert invoke(recovery.snapshot, sid, request, op)[3][recovery.FIELDS[0]] is None
    receipt_calls = [params for method, path, params in calls if "/captures/by-request/" in path]
    assert receipt_calls == [{}] and all(method == "GET" for method, _, _ in calls)


def test_resolved_receipt_is_not_a_cached_authorization(monkeypatch, flow):
    _, sid, op, request, body, value, _, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)
    invoke(recovery.resolve, sid, body["request_id"], value, request, op)

    async def missing(*_args, **_kwargs):
        raise HTTPException(404, "synthetic current source unavailable")

    monkeypatch.setattr(quality, "call", missing)
    result = invoke(recovery.read, sid, request, op)
    assert result["status"] == "unknown" and result["can_start_new"] is False
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.reserve, sid, body | {"request_id": str(uuid4())}, request, op)
    assert exc.value.status_code == 409


def test_late_identity_revocation_before_resolve_keeps_intent(monkeypatch, flow):
    _, sid, op, request, body, value, _, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)
    checks = []

    async def revoked(*_):
        checks.append(1)
        if len(checks) >= 2:
            raise HTTPException(403, "synthetic revoked")

    monkeypatch.setattr(quality, "_identity", revoked)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.resolve, sid, body["request_id"], value, request, op)
    assert exc.value.status_code == 403

    async def restored(*_):
        return "human:alice"

    monkeypatch.setattr(quality, "_identity", restored)
    ref = invoke(recovery.snapshot, sid, request, op)[3]
    assert ref[recovery.FIELDS[0]] == body["request_id"] and ref[recovery.FIELDS[3]] is None


def test_read_evidence_wait_not_cut_off_by_short_cas_budget(monkeypatch, flow):
    import asyncio

    _, sid, op, request, body, value, run, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)

    async def remote(path, *_args, **kwargs):
        if "/captures/" in path:
            assert kwargs["wall_seconds"] == 90
            await asyncio.sleep(0.15)
            return value
        return run

    monkeypatch.setattr(quality, "call", remote)
    monkeypatch.setattr(recovery, "WALL_SECONDS", 0.1)
    monkeypatch.setattr(recovery, "READ_WALL_SECONDS", 0.5)
    assert invoke(recovery.read, sid, request, op)["status"] == "verified_current_read"


def test_capture_registration_survives_post_timeout(c, monkeypatch, flow):
    import asyncio

    h, sid, op, request, body, _, run, _, invoke = flow
    dispatches = []

    async def remote(path, *_args, **kwargs):
        if path.startswith("/v1/quality/captures"):
            dispatches.append(path)
            assert kwargs["wall_seconds"] == 90
            await asyncio.sleep(0.5)
        return run

    monkeypatch.setattr(quality, "call", remote)
    monkeypatch.setattr(quality, "CAPTURE_WALL_SECONDS", 0.25)
    response = c.post(f"/builder/sessions/{sid}/quality/captures", headers=h, json=recovery.wire(body))
    assert response.status_code == 503
    ref = invoke(recovery.snapshot, sid, request, op)[3]
    assert ref[recovery.FIELDS[0]] == body["request_id"] and ref[recovery.FIELDS[3]] is None
    assert len(dispatches) == 1


def test_scope_override_cannot_create_reference(c, flow):
    h, sid, _, _, body, _, _, calls, _ = flow
    response = c.post(f"/builder/sessions/{sid}/quality/captures?tenant=foreign", headers=h, json=recovery.wire(body))
    assert response.status_code == 400 and not calls


def test_new_unknown_intent_does_not_fall_back_to_old_success_bookmark(c, monkeypatch, flow):
    _, sid, op, request, body, _, _, calls, invoke = flow
    old = str(uuid4())

    async def old_bookmark():
        async with recovery.db.SessionLocal() as session:
            row = await session.get(recovery.db.BuilderSession, sid)
            row.last_capture_request_id = old
            await session.commit()

    c.portal.call(old_bookmark)
    invoke(recovery.reserve, sid, body, request, op)

    def remote(req):
        calls.append((req.method, req.url.path, dict(req.url.params)))
        return httpx.Response(404, json={"detail": "unknown original"})

    monkeypatch.setattr(quality, "_transport", httpx.MockTransport(remote))
    h = flow[0]
    response = c.get(f"/builder/sessions/{sid}/quality/state", headers=h)
    assert response.status_code == 200, response.text
    state = response.json()
    assert state["capture_request"]["status"] == "unknown"
    assert state["capture_request"]["can_start_new"] is False
    assert state["references"]["capture"] == {"status": "unavailable", "reference_id": body["request_id"], "value": None}
    assert all(old not in path for _, path, _ in calls)
    assert len(calls) == 1 and calls[0][0] == "GET"


def test_resolved_original_capture_identifier_cannot_change(flow):
    _, sid, op, request, body, value, _, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)
    invoke(recovery.resolve, sid, body["request_id"], value, request, op)
    changed = dict(value, capture_id=str(uuid4()))
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.resolve, sid, body["request_id"], changed, request, op)
    assert exc.value.status_code == 409


@pytest.mark.parametrize("user,tenant,role", [("bob", None, Role.ADMIN), ("alice", "foreign", Role.ADMIN), ("alice", None, Role.USER)])
def test_reference_is_current_human_and_tenant_scoped(flow, user, tenant, role):
    _, sid, op, request, body, _, _, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)
    other = Operator(user, tenant or op.tenant, role)
    with pytest.raises(HTTPException) as exc:
        invoke(recovery.read, sid, request, other)
    assert exc.value.status_code in {403, 404}


def test_capture_rpc_budget_is_explicit_and_unrelated_calls_remain_30(c, monkeypatch, flow):
    h, sid, _, _, body, _, run, _, _ = flow
    seen = []

    def remote(req):
        seen.append((req.url.path, req.extensions["timeout"]["read"]))
        if req.url.path.endswith("/preview"):
            return httpx.Response(200, json={"run_id": body["run_id"], "source_last_seq": body["expected_last_seq"]})
        return httpx.Response(200, json=run)

    monkeypatch.setattr(quality, "_transport", httpx.MockTransport(remote))
    response = c.post(
        f"/builder/sessions/{sid}/quality/captures/preview", headers=h, json={k: body[k] for k in ["run_id", "fields", "expected_last_seq"]}
    )
    assert response.status_code == 200
    assert seen == [("/v1/runs/formal-run", 30), ("/v1/quality/captures/preview", 90), ("/v1/runs/formal-run", 30)]


def test_replacement_old_evidence_read_is_outside_short_registration_cas(monkeypatch, flow):
    import asyncio

    _, sid, op, request, body, value, run, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)
    invoke(recovery.resolve, sid, body["request_id"], value, request, op)

    async def slow_evidence(path, *_args, **_kwargs):
        if "/captures/by-request/" in path:
            await asyncio.sleep(0.15)
            return value
        return run

    monkeypatch.setattr(quality, "call", slow_evidence)
    monkeypatch.setattr(recovery, "WALL_SECONDS", 0.1)
    monkeypatch.setattr(recovery, "READ_WALL_SECONDS", 0.5)
    new = body | {"request_id": str(uuid4())}
    invoke(recovery.reserve, sid, new, request, op)
    assert invoke(recovery.snapshot, sid, request, op)[3][recovery.FIELDS[0]] == new["request_id"]


def test_resolve_source_has_independent_budget_before_final_cas(monkeypatch, flow):
    import asyncio

    _, sid, op, request, body, value, run, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)

    async def slow_source(*_args):
        await asyncio.sleep(0.15)
        return "synthetic", run

    monkeypatch.setattr(quality, "capture_source", slow_source)
    monkeypatch.setattr(recovery, "WALL_SECONDS", 0.1)
    assert invoke(recovery.resolve, sid, body["request_id"], value, request, op) is True


def test_replacement_confirmation_covers_both_real_evidence_wait_phases(c, monkeypatch, flow):
    import asyncio
    from copy import deepcopy

    h, sid, op, request, body, value, run, _, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)
    invoke(recovery.resolve, sid, body["request_id"], value, request, op)
    new = body | {"request_id": str(uuid4())}
    current = deepcopy(value)
    current["capture_id"] = str(uuid4())
    current["request_binding"].update(request_id=new["request_id"], request_digest=recovery.digest(recovery.wire(new)))
    writes = []

    async def remote(path, *_args, **_kwargs):
        if "/captures/by-request/" in path:
            await asyncio.sleep(0.15)
            return value
        if path.startswith("/v1/quality/captures?"):
            writes.append(path)
            await asyncio.sleep(0.15)
            return current
        return run

    monkeypatch.setattr(quality, "call", remote)
    monkeypatch.setattr(quality, "CAPTURE_WALL_SECONDS", 0.25)
    monkeypatch.setattr(quality, "CAPTURE_REPLACEMENT_WALL_SECONDS", 0.8)
    response = c.post(f"/builder/sessions/{sid}/quality/captures", headers=h, json=recovery.wire(new))
    assert response.status_code == 200, response.text
    assert len(writes) == 1 and response.json()["capture_id"] == current["capture_id"]


def test_dedicated_capture_recovery_does_not_read_other_regression_or_dataset(c, flow):
    h, sid, op, request, body, _, _, calls, invoke = flow
    invoke(recovery.reserve, sid, body, request, op)
    response = c.get(f"/builder/sessions/{sid}/quality/capture-recovery", headers=h)
    assert response.status_code == 200, response.text
    assert response.json()["request_id"] == body["request_id"] and response.json()["status"] == "verified_current_read"
    assert sum("/captures/by-request/" in path for _, path, _ in calls) == 1
    assert all("regressions" not in path and "datasets" not in path for _, path, _ in calls)
