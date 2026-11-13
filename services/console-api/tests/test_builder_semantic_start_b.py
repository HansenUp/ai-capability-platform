"""Pinned clean-start recovery contracts; synthetic handlers, native/model zero."""
import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

from console_api import builder_conversation_start as starts
from console_api import builder_semantic_service_v1 as semantic_service
from console_api import db
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest


@pytest.fixture
def clean_start(c, monkeypatch):
    monkeypatch.setenv("CONSOLE_BUILDER_SEMANTIC_VERSION", "builder-semantic-extract-v6")
    headers = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": uuid4().hex,
               "X-AI-User-Token": "synthetic"}
    op = Operator("alice", headers["X-Console-Tenant"], Role.ADMIN)
    body = {"request_id": str(uuid4()), "message": "Create an assistant. Preserve this complete original request."}
    calls = []
    mode = {"crash": False}
    original_semantic_plan = semantic_service.plan
    async def identity(*args):
        return "human:" + args[1].user
    monkeypatch.setattr(starts, "_identity", identity)
    async def semantic_plan(sid, value, request, operator, **kwargs):
        async with db.SessionLocal() as s:
            row = await s.get(db.BuilderSession, sid)
            selected = row.startup_planning_protocol
            assert selected in {"builder-semantic-extract-v5", "builder-semantic-extract-v6", "builder-semantic-extract-v7",
                                     "builder-semantic-extract-v8",
                                     "builder-semantic-extract-v9"}
            calls.append((sid, selected))
            if mode["crash"]:
                raise HTTPException(503, "Synthetic crash after Session commit and before Turn persistence")
            selected_contract = semantic_service.versions.get(selected)
            original = value.model_dump(exclude_none=True)
            s.add(db.BuilderConversationTurn(id=uuid4().hex, session_id=sid, tenant_id=operator.tenant,
                user_id=operator.user, request_id=value.request_id,
                input={**original, "semantic_protocol": semantic_service.PROTOCOL,
                    "semantic_extract_protocol": selected, "semantic_extract_contract_digest": selected_contract.contract_digest()},
                input_digest=payload_digest(original), state="completed",
                result={"decision": "clarify", "question": "Who will use this assistant?"}))
            await s.commit()
    monkeypatch.setattr(semantic_service, "plan", semantic_plan)
    legacy_calls = []
    async def legacy_plan(*args, **kwargs):
        legacy_calls.append(args[0])
        raise HTTPException(503, "Synthetic legacy planner not invoked during semantic tests")
    monkeypatch.setattr(starts.conversation, "plan", legacy_plan)
    return SimpleNamespace(c=c, h=headers, op=op, body=body, calls=calls, legacy_calls=legacy_calls,
        mode=mode, original_semantic_plan=original_semantic_plan,
        path="/builder/conversation-starts/" + body["request_id"])


def post(env, **changes):
    return env.c.post("/builder/conversation-starts", headers=env.h, json={**env.body, **changes})


@pytest.mark.parametrize("protocol", ["builder-semantic-extract-v5", "builder-semantic-extract-v6", "builder-semantic-extract-v7",
                                     "builder-semantic-extract-v8",
                                     "builder-semantic-extract-v9"])
def test_explicit_new_protocol_is_pinned_before_dispatch_and_replays_without_model(clean_start, protocol, monkeypatch):
    env = clean_start
    monkeypatch.setenv("CONSOLE_BUILDER_SEMANTIC_VERSION", protocol)
    first = post(env, planning_protocol=protocol)
    assert first.status_code == 200
    value = first.json()
    assert value["protocol"] == starts.PROTOCOL and value["planning_protocol"] == protocol
    assert value["turn"]["input"]["semantic_extract_protocol"] == protocol
    assert value["turn"]["input"]["message"] == env.body["message"]
    assert value["turn"]["result"]["decision"] == "clarify" and value["state"] == "completed"
    assert post(env, planning_protocol=protocol).json()["replayed"] is True and len(env.calls) == 1
    async def original_row():
        async with db.SessionLocal() as s:
            row = await s.get(db.BuilderSession, value["session_id"])
            return row.startup_planning_protocol, row.startup_input_digest, row.startup_planning_contract_digest
    stored_protocol, stored_digest, stored_contract = env.c.portal.call(original_row)
    assert stored_protocol == protocol and stored_digest == payload_digest({**env.body, "planning_protocol": protocol})
    assert stored_contract == semantic_service.versions.get(protocol).contract_digest()
    assert env.c.get("/agents", headers=env.h).json() == [] and not env.legacy_calls


def test_old_null_protocol_retains_original_digest_and_never_follows_new_default(clean_start, monkeypatch):
    env = clean_start
    monkeypatch.setenv("CONSOLE_BUILDER_SEMANTIC_VERSION", "builder-semantic-extract-v6")
    sid = starts.session_id(UUID(env.body["request_id"]), env.op)
    old_digest = payload_digest(env.body)
    async def old_row():
        async with db.SessionLocal() as s:
            s.add(db.BuilderSession(id=sid, tenant_id=env.op.tenant, user_id=env.op.user, agent_id="agent-" + sid[:32],
                version="1", startup_request_id=env.body["request_id"], startup_message=env.body["message"],
                startup_input_digest=old_digest, startup_planning_protocol=None, revision=1))
            await s.commit()
    env.c.portal.call(old_row)
    value = env.c.get(env.path, headers=env.h).json()
    assert value["state"] == "unknown" and value.get("planning_protocol") is None
    assert post(env).json()["state"] == "unknown" and env.calls == [] and env.legacy_calls == []
    async def unchanged():
        async with db.SessionLocal() as s:
            row = await s.get(db.BuilderSession, sid)
            return row.startup_input_digest, row.startup_planning_protocol
    assert env.c.portal.call(unchanged) == (old_digest, None)


def test_predispatch_crash_stays_unknown_under_default_drift_and_never_retries(clean_start, monkeypatch):
    env = clean_start
    env.mode["crash"] = True
    monkeypatch.setenv("CONSOLE_BUILDER_SEMANTIC_VERSION", "builder-semantic-extract-v6")
    first = post(env)
    assert first.status_code == 200 and first.json()["state"] == "unknown"
    assert first.json()["turn"] is None and first.json()["planning_protocol"] == "builder-semantic-extract-v6"
    for default in ["builder-semantic-extract-v5", "unsupported-new-default"]:
        monkeypatch.setenv("CONSOLE_BUILDER_SEMANTIC_VERSION", default)
        assert env.c.get(env.path, headers=env.h).json()["planning_protocol"] == "builder-semantic-extract-v6"
        replay = post(env)
        assert replay.status_code == 200 and replay.json()["state"] == "unknown"
        assert replay.json()["planning_protocol"] == "builder-semantic-extract-v6"
    assert len(env.calls) == 1 and env.legacy_calls == []


def test_same_start_identifier_cannot_change_explicit_protocol(clean_start):
    env = clean_start
    assert post(env, planning_protocol="builder-semantic-extract-v6").status_code == 200
    changed = post(env, planning_protocol="builder-semantic-extract-v5")
    assert changed.status_code == 409 and len(env.calls) == 1


def test_concurrent_clean_start_is_single_pinned_claim(clean_start):
    env = clean_start
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda _: post(env, planning_protocol="builder-semantic-extract-v6"), range(2)))
    assert all(r.status_code == 200 for r in results)
    assert len({r.json()["session_id"] for r in results}) == 1 and len(env.calls) == 1


def test_missing_turn_cancel_creates_original_protocol_tombstone_without_dispatch(clean_start, monkeypatch):
    env = clean_start
    env.mode["crash"] = True
    assert post(env, planning_protocol="builder-semantic-extract-v6").json()["state"] == "unknown"
    monkeypatch.setenv("CONSOLE_BUILDER_SEMANTIC_VERSION", "builder-semantic-extract-v5")
    cancelled = env.c.post(env.path + "/cancel", headers=env.h)
    assert cancelled.status_code == 200
    value = cancelled.json()
    assert value["state"] == "failed" and value["planning_protocol"] == "builder-semantic-extract-v6"
    assert value["turn"]["state"] == "cancelled"
    assert value["turn"]["input"]["semantic_extract_protocol"] == "builder-semantic-extract-v6"
    assert value["turn"]["input"]["message"] == env.body["message"]
    assert env.c.post(env.path + "/cancel", headers=env.h).json()["turn"]["id"] == value["turn"]["id"]
    assert post(env, planning_protocol="builder-semantic-extract-v6").json()["turn"]["state"] == "cancelled"
    assert len(env.calls) == 1 and env.legacy_calls == []


def test_late_semantic_dispatch_cannot_revive_cancelled_start_or_call_provider(clean_start, monkeypatch):
    env = clean_start
    entered, release = threading.Event(), threading.Event()
    async def delayed_identity(*args):
        entered.set()
        assert await asyncio.to_thread(release.wait, 10)
        return "human:alice"
    async def forbid_context(*args, **kwargs):
        raise AssertionError("A cancelled original startup must not discover or call a provider")
    monkeypatch.setattr(semantic_service, "plan", env.original_semantic_plan)
    monkeypatch.setattr(semantic_service, "_identity", delayed_identity)
    monkeypatch.setattr(semantic_service, "current_context", forbid_context)
    with ThreadPoolExecutor(max_workers=1) as worker:
        future = worker.submit(lambda: post(env, planning_protocol="builder-semantic-extract-v6"))
        try:
            assert entered.wait(5)
            cancelled = env.c.post(env.path + "/cancel", headers=env.h)
            assert cancelled.status_code == 200 and cancelled.json()["turn"]["state"] == "cancelled"
        finally:
            release.set()
        response = future.result(timeout=10)
    assert response.status_code == 200 and response.json()["turn"]["state"] == "cancelled"
    assert env.c.get("/agents", headers=env.h).json() == []


@pytest.mark.parametrize("status", [401, 403])
def test_identity_revocation_is_not_masked_as_unknown(clean_start, monkeypatch, status):
    env = clean_start
    env.mode["crash"] = True
    assert post(env, planning_protocol="builder-semantic-extract-v6").status_code == 200
    async def denied(*args, **kwargs):
        raise HTTPException(status, "Synthetic revoked identity")
    monkeypatch.setattr(starts, "_identity", denied)
    assert env.c.get(env.path, headers=env.h).status_code == status
    assert len(env.calls) == 1


def test_other_user_cannot_restore_original_startup(clean_start):
    env = clean_start
    assert post(env, planning_protocol="builder-semantic-extract-v6").status_code == 200
    response = env.c.get(env.path, headers={**env.h, "X-Console-User": "bob"})
    assert response.status_code == 404 and len(env.calls) == 1


@pytest.mark.parametrize("mutation", ["unknown_protocol", "changed_contract", "legacy_with_contract"])
def test_persisted_startup_protocol_and_contract_cannot_be_reinterpreted(clean_start, mutation):
    env = clean_start
    env.mode["crash"] = True
    first = post(env, planning_protocol="builder-semantic-extract-v6")
    assert first.status_code == 200
    sid = first.json()["session_id"]
    async def alter():
        async with db.SessionLocal() as s:
            row = await s.get(db.BuilderSession, sid)
            if mutation == "unknown_protocol":
                row.startup_planning_protocol = "unsupported-new-protocol"
            elif mutation == "changed_contract":
                row.startup_planning_contract_digest = "f" * 64
            else:
                row.startup_planning_protocol = None
            await s.commit()
    env.c.portal.call(alter)
    assert env.c.get(env.path, headers=env.h).status_code == 409
    assert post(env, planning_protocol="builder-semantic-extract-v6").status_code == 409
    assert env.c.post(env.path + "/cancel", headers=env.h).status_code == 409
    assert len(env.calls) == 1 and env.legacy_calls == []
