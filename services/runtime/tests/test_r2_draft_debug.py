"""真正本机Mock草稿执行：签名来源、不可变快照、共享锁、未知写与私有样例。"""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import auth, draft_debug, workbench
from runtime.api.auth import Principal
from runtime.state import db
from runtime.state.db import AgentVersion, DebugAttempt, DebugCase, DebugEvent, WorkbenchScope

KEY = "test-only-draft-console-secret-32-bytes-minimum"


@pytest.fixture
def debug_client(monkeypatch: pytest.MonkeyPatch, client: Any) -> Iterator[tuple[TestClient, IdP]]:
    provider = IdP()
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(auth.settings, auth_required=True, jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE),
    )
    auth.set_transport_for_tests(provider.transport())
    monkeypatch.setenv("RUNTIME_DRAFT_DEBUG", "1")
    monkeypatch.setenv("DRAFT_DEBUG_CONSOLE_SECRET", KEY)
    app = FastAPI()
    app.include_router(draft_debug.router)
    app.include_router(workbench.router)
    with TestClient(app) as direct:
        yield direct, provider

    async def cleanup() -> None:
        async with db.SessionLocal() as session:
            rows = list((await session.scalars(select(DebugAttempt))).all())
            for row in rows:
                scope = await session.get(WorkbenchScope, row.scope_id)
                if scope and scope.active_attempt == row.attempt_id:
                    scope.active_attempt = None
            await session.execute(delete(DebugCase))
            await session.execute(delete(DebugEvent))
            await session.execute(delete(DebugAttempt))
            await session.commit()

    client.portal.call(cleanup)
    auth.set_transport_for_tests(None)


def headers(provider: IdP, subject: str = "debug-user", tenant: str = "debug-tenant") -> dict[str, str]:
    return bearer(provider.token({"sub": subject, "tenant": tenant}))


def body(subject: str = "debug-user", tenant: str = "debug-tenant", **changes: Any) -> dict[str, Any]:
    value = {
        "attempt_id": str(uuid4()),
        "snapshot": {
            "agent_id": "unpublished-source",
            "version": "draft-1",
            "system_prompt": "只读调试",
            "model_alias": "default-chat",
            "harness": "mock",
            "config": {"tools": ["echo"]},
        },
        "text": "草稿试跑",
        "source_digest": "0" * 64,
        "mock_override": True,
        "console_receipt": {"issued_at": int(time.time()), "signature": "0" * 64},
    }
    value.update(changes)
    value["source_digest"] = draft_debug.snapshot_digest(draft_debug.Snapshot.model_validate(value["snapshot"]))
    parsed = draft_debug.PrepareBody.model_validate(value)
    value["console_receipt"]["signature"] = draft_debug.console_signature(
        parsed, Principal(subject="human:" + subject, tenant_id=tenant), KEY
    )
    return value


def prepare(pair: tuple[TestClient, IdP], **changes: Any) -> tuple[dict[str, Any], dict[str, str]]:
    c, provider = pair
    h = headers(provider)
    response = c.post("/v1/draft-debug/attempts", headers=h, json=body(**changes))
    assert response.status_code == 200, response.text
    return response.json(), h


def evidence(row: dict[str, Any], **extra: Any) -> dict[str, Any]:
    stamp = int(time.time())
    principal = Principal(subject="human:debug-user", tenant_id="debug-tenant")
    signature = draft_debug.execution_signature(
        row["attempt_id"], row["fingerprint"], row["revision"], row["snapshot_digest"], stamp, principal, KEY
    )
    return {
        "fingerprint": row["fingerprint"],
        "revision": row["revision"],
        "console_receipt": {"issued_at": stamp, "signature": signature},
        **extra,
    }


def case_evidence(row: dict[str, Any]) -> dict[str, Any]:
    return {"fingerprint": row["fingerprint"], "revision": row["revision"]}


def test_actual_mock_execution_is_not_published_run_and_private_case(
    debug_client: tuple[TestClient, IdP], client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    c, provider = debug_client
    calls = []
    original = draft_debug.MockHarness.run_turn

    async def tracked(self: Any, *args: Any, **kwargs: Any):
        calls.append(True)
        async for item in original(self, *args, **kwargs):
            yield item

    monkeypatch.setattr(draft_debug.MockHarness, "run_turn", tracked)
    row, h = prepare(debug_client, text='!tool echo {"message":"本地回显"}')
    executed = c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json=evidence(row))
    assert executed.status_code == 200, executed.text
    done = executed.json()
    assert done["status"] == "COMMITTED" and done["formal_run"] is False and done["debug_id"].startswith("debug_")
    assert len(calls) == 2 and "本地回显" in done["result"]["text"]
    assert done["result"]["usage"]["model"] == "mock" and done["result"]["cost"] is None
    records = c.get(f"/v1/draft-debug/attempts/{row['attempt_id']}/events", headers=h).json()["items"]
    assert [r["type"] for r in records].count("tool.result") == 1
    assert records[-1]["type"] == "debug.completed"
    assert c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json=evidence(row)).status_code == 409
    ack = c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/acknowledge", headers=h, json=evidence(done)).json()
    case = c.post(
        f"/v1/draft-debug/attempts/{row['attempt_id']}/case",
        headers=h,
        json={**case_evidence(ack), "label": "合成回显用例", "confirm": True},
    )
    assert case.status_code == 200 and case.json()["formal_evaluation_evidence"] is False
    assert c.get("/v1/draft-debug/cases", headers=h).json()["items"][0]["label"] == "合成回显用例"
    assert c.get("/v1/draft-debug/cases", headers=headers(provider, "other")).json()["items"] == []

    async def check_formal() -> None:
        async with db.SessionLocal() as session:
            assert await session.scalar(select(AgentVersion).where(AgentVersion.agent_id == "unpublished-source")) is None

    client.portal.call(check_formal)


def test_disabled_and_no_secret_fail_closed(debug_client: tuple[TestClient, IdP], monkeypatch: pytest.MonkeyPatch) -> None:
    c, provider = debug_client
    monkeypatch.delenv("RUNTIME_DRAFT_DEBUG")
    assert c.get("/v1/draft-debug/attempts", headers=headers(provider)).status_code == 503
    monkeypatch.setenv("RUNTIME_DRAFT_DEBUG", "1")
    monkeypatch.delenv("DRAFT_DEBUG_CONSOLE_SECRET")
    assert c.get("/v1/draft-debug/attempts", headers=headers(provider)).status_code == 503


def test_anonymous_and_service_identity_rejected(debug_client: tuple[TestClient, IdP]) -> None:
    c, provider = debug_client
    assert c.get("/v1/draft-debug/attempts").status_code == 401
    service = bearer(provider.token({"sub": "service-account-client", "azp": "client", "client_id": "client", "tenant": "debug-tenant"}))
    assert c.get("/v1/draft-debug/attempts", headers=service).status_code == 403


@pytest.mark.parametrize("change", ["bad_signature", "expired", "different_user", "different_tenant", "changed_snapshot", "changed_input"])
def test_console_receipt_is_bound_to_verified_source_and_identity(debug_client: tuple[TestClient, IdP], change: str) -> None:
    c, provider = debug_client
    value = body()
    h = headers(provider)
    if change == "bad_signature":
        value["console_receipt"]["signature"] = "0" * 64
    if change == "expired":
        value["console_receipt"]["issued_at"] -= 120
    if change == "different_user":
        h = headers(provider, "other")
    if change == "different_tenant":
        h = headers(provider, tenant="other")
    if change == "changed_snapshot":
        value["snapshot"]["system_prompt"] = "tampered"
    if change == "changed_input":
        value["text"] = "tampered"
    response = c.post("/v1/draft-debug/attempts", headers=h, json=value)
    assert response.status_code in {403, 409}
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "patch",
    [
        {"mock_override": False},
        {
            "snapshot": {
                "agent_id": "a",
                "version": "1",
                "system_prompt": "p",
                "model_alias": "real",
                "harness": "real",
                "config": {"tools": ["ticket.close_batch"]},
            }
        },
        {
            "snapshot": {
                "agent_id": "a",
                "version": "1",
                "system_prompt": "p",
                "model_alias": "real",
                "harness": "real",
                "config": {"skills": [{"name": "skill"}]},
            }
        },
    ],
)
def test_mock_override_and_safe_tool_profile_are_explicit(debug_client: tuple[TestClient, IdP], patch: dict[str, Any]) -> None:
    c, provider = debug_client
    response = c.post("/v1/draft-debug/attempts", headers=headers(provider), json=body(**patch))
    assert response.status_code in {409, 422}


def test_reload_and_other_owner_do_not_unlock_or_expose(debug_client: tuple[TestClient, IdP]) -> None:
    c, provider = debug_client
    row, h = prepare(debug_client)
    assert c.get("/v1/draft-debug/attempts", headers=h).json()["active"]["attempt_id"] == row["attempt_id"]
    other = headers(provider, "other")
    assert c.get(f"/v1/draft-debug/attempts/{row['attempt_id']}", headers=other).status_code == 404
    assert c.get(f"/v1/draft-debug/attempts/{row['attempt_id']}/events", headers=other).status_code == 404
    assert c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/acknowledge", headers=other, json=evidence(row)).status_code == 404
    assert c.post("/v1/draft-debug/attempts", headers=h, json=body()).status_code == 409
    assert c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/acknowledge", headers=h, json=evidence(row)).status_code == 409
    canceled = c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/acknowledge", headers=h, json=evidence(row, cancel_prepared=True))
    assert canceled.status_code == 200 and canceled.json()["status"] == "CANCELED"
    assert c.post("/v1/draft-debug/attempts", headers=h, json=body()).status_code == 200


def test_bad_revision_and_fingerprint_do_not_execute(debug_client: tuple[TestClient, IdP]) -> None:
    c, _ = debug_client
    row, h = prepare(debug_client)
    assert (
        c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json={**evidence(row), "revision": 9}).status_code == 403
    )
    assert (
        c.post(
            f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json={**evidence(row), "fingerprint": "0" * 64}
        ).status_code
        == 403
    )
    assert c.get(f"/v1/draft-debug/attempts/{row['attempt_id']}/events", headers=h).json()["items"] == []


def test_unknown_execution_never_repeats_and_requires_explicit_ack(
    debug_client: tuple[TestClient, IdP], monkeypatch: pytest.MonkeyPatch
) -> None:
    c, _ = debug_client
    row, h = prepare(debug_client)
    calls = []

    async def fail(*args: Any) -> dict[str, Any]:
        calls.append(True)
        raise RuntimeError("simulated disconnect")

    monkeypatch.setattr(draft_debug, "run_mock", fail)
    result = c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json=evidence(row)).json()
    assert result["status"] == "FAILED_UNKNOWN" and len(calls) == 1
    assert c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json=evidence(result)).status_code == 409
    assert c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/acknowledge", headers=h, json=evidence(result)).status_code == 409
    assert (
        c.post(
            f"/v1/draft-debug/attempts/{row['attempt_id']}/acknowledge", headers=h, json=evidence(result, acknowledge_unknown=True)
        ).status_code
        == 200
    )
    assert len(calls) == 1


def test_shared_workbench_lock_blocks_both_directions(debug_client: tuple[TestClient, IdP], client: Any) -> None:
    c, _ = debug_client
    row, h = prepare(debug_client)
    # 普通工作台不能把调试锁当成可新建任务；调试锁必须在本通道本人恢复。
    response = c.post("/v1/workbench/create-attempts", headers=h, json={"attempt_id": str(uuid4()), "agent_id": "demo", "text": "blocked"})
    assert response.status_code == 409
    c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/acknowledge", headers=h, json=evidence(row, cancel_prepared=True))
    scope_id = None

    async def lock_other() -> None:
        nonlocal scope_id
        p = auth.Principal(subject="human:debug-user", tenant_id="debug-tenant", auth_method="user", token="not-persisted")  # noqa: S106 — explicit noncredential test sentinel
        scope_id = workbench.user_scope(p)
        async with db.SessionLocal() as session:
            scope = await workbench.lock_scope(session, scope_id)
            scope.active_attempt = str(uuid4())
            await session.commit()

    client.portal.call(lock_other)
    assert c.get("/v1/draft-debug/attempts", headers=h).json()["other_workbench_active"] is True
    assert c.post("/v1/draft-debug/attempts", headers=h, json=body()).status_code == 409

    async def unlock() -> None:
        async with db.SessionLocal() as session:
            scope = await session.get(WorkbenchScope, scope_id)
            scope.active_attempt = None
            await session.commit()

    client.portal.call(unlock)


def test_private_case_requires_ack_and_confirm(debug_client: tuple[TestClient, IdP]) -> None:
    c, _ = debug_client
    row, h = prepare(debug_client)
    done = c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json=evidence(row)).json()
    assert (
        c.post(
            f"/v1/draft-debug/attempts/{row['attempt_id']}/case", headers=h, json={**case_evidence(done), "label": "case", "confirm": True}
        ).status_code
        == 409
    )
    ack = c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/acknowledge", headers=h, json=evidence(done)).json()
    assert (
        c.post(
            f"/v1/draft-debug/attempts/{row['attempt_id']}/case", headers=h, json={**case_evidence(ack), "label": "case", "confirm": False}
        ).status_code
        == 409
    )
    first = c.post(
        f"/v1/draft-debug/attempts/{row['attempt_id']}/case", headers=h, json={**case_evidence(ack), "label": "case", "confirm": True}
    )
    repeat = c.post(
        f"/v1/draft-debug/attempts/{row['attempt_id']}/case", headers=h, json={**case_evidence(ack), "label": "case", "confirm": True}
    )
    assert first.json() == repeat.json()
    assert (
        c.post(
            f"/v1/draft-debug/attempts/{row['attempt_id']}/case",
            headers=h,
            json={**case_evidence(ack), "label": "different", "confirm": True},
        ).status_code
        == 409
    )


def test_replayed_prepare_freezes_same_input_and_does_not_create_twice(debug_client: tuple[TestClient, IdP]) -> None:
    c, provider = debug_client
    value = body()
    h = headers(provider)
    first = c.post("/v1/draft-debug/attempts", headers=h, json=value)
    second = c.post("/v1/draft-debug/attempts", headers=h, json=value)
    assert first.json() == second.json()
    changed = body(attempt_id=value["attempt_id"], text="changed")
    assert c.post("/v1/draft-debug/attempts", headers=h, json=changed).status_code == 409


def test_sse_and_incremental_events_restore_real_text(debug_client: tuple[TestClient, IdP]) -> None:
    c, _ = debug_client
    row, h = prepare(debug_client)
    c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json=evidence(row))
    response = c.get(f"/v1/draft-debug/attempts/{row['attempt_id']}/stream", headers=h)
    assert "event: text.delta" in response.text and "event: done" in response.text
    records = c.get(f"/v1/draft-debug/attempts/{row['attempt_id']}/events?since_seq=1", headers=h).json()["items"]
    assert all(item["seq"] > 1 for item in records)
    assert c.get(f"/v1/draft-debug/attempts/{row['attempt_id']}/events?since_seq=-1", headers=h).status_code == 422


def test_execute_requires_fresh_console_proof(debug_client: tuple[TestClient, IdP]) -> None:
    c, _ = debug_client
    row, h = prepare(debug_client)
    assert c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json=case_evidence(row)).status_code == 403
    stale = evidence(row)
    stale["console_receipt"]["issued_at"] -= 120
    assert c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json=stale).status_code == 403
    assert c.get(f"/v1/draft-debug/attempts/{row['attempt_id']}/events", headers=h).json()["items"] == []


def test_expired_execution_reconcile_never_reexecutes_or_unconditionally_unlocks(debug_client: tuple[TestClient, IdP], client: Any) -> None:
    c, _ = debug_client
    row, h = prepare(debug_client)

    async def interrupted(expired: bool) -> None:
        async with db.SessionLocal() as session:
            stored = await session.get(DebugAttempt, row["attempt_id"])
            stored.status = "EXECUTING"
            stored.revision = 2
            stored.execution_started_at = datetime.now(UTC) - timedelta(seconds=31 if expired else 0)
            await session.commit()

    client.portal.call(interrupted, False)
    active = c.get(f"/v1/draft-debug/attempts/{row['attempt_id']}", headers=h).json()
    assert c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/reconcile", headers=h, json=evidence(active)).status_code == 409
    client.portal.call(interrupted, True)
    unknown = c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/reconcile", headers=h, json=evidence(active)).json()
    assert unknown["status"] == "FAILED_UNKNOWN" and unknown["acknowledged"] is False
    assert c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json=evidence(unknown)).status_code == 409
    assert c.post("/v1/draft-debug/attempts", headers=h, json=body()).status_code == 409
    client.portal.call(draft_debug.event, row["debug_id"], "debug.completed", {"should_not_be_stored": True})
    assert c.get(f"/v1/draft-debug/attempts/{row['attempt_id']}/events", headers=h).json()["items"] == []
    ack = c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/acknowledge", headers=h, json=evidence(unknown, acknowledge_unknown=True))
    assert ack.status_code == 200 and ack.json()["acknowledged"] is True


def test_snapshot_integrity_is_not_reinterpreted(debug_client: tuple[TestClient, IdP], client: Any) -> None:
    c, _ = debug_client
    row, h = prepare(debug_client)

    async def tamper() -> None:
        async with db.SessionLocal() as session:
            stored = await session.get(DebugAttempt, row["attempt_id"])
            stored.snapshot = stored.snapshot | {"system_prompt": "changed after freeze"}
            await session.commit()

    client.portal.call(tamper)
    assert c.post(f"/v1/draft-debug/attempts/{row['attempt_id']}/execute", headers=h, json=evidence(row)).status_code == 409
    assert c.get(f"/v1/draft-debug/attempts/{row['attempt_id']}/events", headers=h).json()["items"] == []
