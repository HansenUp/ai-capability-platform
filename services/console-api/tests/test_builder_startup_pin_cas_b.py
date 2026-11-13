"""Original startup pin CAS and drift probes; no model/network invocation."""
import os
from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.dml import Update
from starlette.requests import Request
from test_builder_semantic_service_v1 import setup  # noqa: F401 - transitive pytest fixture
from test_builder_semantic_start_b import clean_start  # noqa: F401 - pytest fixture
from test_builder_semantic_v5_service_integration import integrated  # noqa: F401 - pytest fixture

from console_api import builder_semantic_runtime_v5 as runtime_adapter
from console_api import builder_semantic_service_v1 as service
from console_api import db
from console_api.builder_contracts import payload_digest


def seed(env):
    env.mode["crash"] = True
    response = env.c.post("/builder/conversation-starts", headers=env.h,
                         json={**env.body, "planning_protocol": "builder-semantic-extract-v6"})
    assert response.status_code == 200 and response.json()["state"] == "unknown"
    return response.json()["session_id"]


def changed_fields(kind):
    if kind == "pin":
        return {"startup_planning_protocol": "builder-semantic-extract-v5",
                "startup_planning_contract_digest": service.versions.get("builder-semantic-extract-v5").contract_digest()}
    if kind == "contract":
        return {"startup_planning_contract_digest": "f" * 64}
    if kind == "intent":
        return {"startup_input_digest": "f" * 64}
    if kind == "message":
        return {"startup_message": "A concurrently changed original instruction"}
    return {"pending_action_id": "concurrent-action"}


def preclaim_mutation(monkeypatch, sid, kind):
    original_execute = AsyncSession.execute
    injected = []
    async def execute(s, statement, *args, **kwargs):
        if (not injected and isinstance(statement, Update)
                and statement.table.name == db.BuilderSession.__tablename__):
            injected.append(kind)
            await original_execute(s, update(db.BuilderSession).where(db.BuilderSession.id == sid)
                .values(**changed_fields(kind)).execution_options(synchronize_session=False))
        return await original_execute(s, statement, *args, **kwargs)
    monkeypatch.setattr(AsyncSession, "execute", execute)
    return injected


async def count_turns(sid):
    async with db.SessionLocal() as s:
        return len((await s.scalars(select(db.BuilderConversationTurn).where(db.BuilderConversationTurn.session_id == sid))).all())


@pytest.mark.parametrize("mutation", ["bad_digest", "unknown_protocol", "missing_contract"])
def test_malformed_original_turn_contract_is_controlled_409(clean_start, mutation):  # noqa: F811
    env = clean_start
    response = env.c.post("/builder/conversation-starts", headers=env.h,
                         json={**env.body, "planning_protocol": "builder-semantic-extract-v6"})
    assert response.status_code == 200
    tid = response.json()["turn"]["id"]
    async def alter():
        async with db.SessionLocal() as s:
            turn = await s.get(db.BuilderConversationTurn, tid)
            original = deepcopy(turn.input)
            if mutation == "bad_digest":
                original["semantic_extract_contract_digest"] = "f" * 64
            elif mutation == "unknown_protocol":
                original["semantic_extract_protocol"] = "unknown-protocol"
            else:
                original.pop("semantic_extract_contract_digest")
            turn.input = original
            await s.commit()
    env.c.portal.call(alter)
    observed = env.c.get(env.path, headers=env.h)
    assert observed.status_code == 409 and len(env.calls) == 1


@pytest.mark.parametrize("kind", ["pin", "contract", "intent", "message", "pending"])
def test_cancel_claim_binds_snapshot_before_creating_tombstone(clean_start, monkeypatch, kind):  # noqa: F811
    env = clean_start
    sid = seed(env)
    injected = preclaim_mutation(monkeypatch, sid, kind)
    response = env.c.post(env.path + "/cancel", headers=env.h)
    assert response.status_code in {200, 409}
    assert injected == [kind] and env.c.portal.call(count_turns, sid) == 0
    assert len(env.calls) == 1


@pytest.mark.parametrize("kind", ["pin", "contract", "intent", "message", "pending"])
def test_first_semantic_plan_claim_binds_original_startup_snapshot(clean_start, monkeypatch, kind):  # noqa: F811
    env = clean_start
    sid = seed(env)
    context_calls = []
    async def identity(*args):
        return "human:alice"
    async def forbidden_context(*args, **kwargs):
        context_calls.append("unexpected")
        raise HTTPException(503, "Synthetic context stops before any model or network")
    monkeypatch.setattr(service, "_identity", identity)
    monkeypatch.setattr(service, "current_context", forbidden_context)
    injected = preclaim_mutation(monkeypatch, sid, kind)
    response = env.c.post(f"/builder/semantic/sessions/{sid}/turns", headers=env.h,
        json={"request_id": "start-" + env.body["request_id"], "message": env.body["message"], "expected_revision": 0})
    assert response.status_code == 409
    assert injected == [kind] and env.c.portal.call(count_turns, sid) == 0 and context_calls == []


def test_pin_drift_during_context_await_is_rejected_before_runtime_dispatch(clean_start, monkeypatch):  # noqa: F811
    env = clean_start
    sid = seed(env)
    async def identity(*args):
        return "human:alice"
    async def context(session_id, request, op):
        async with db.SessionLocal() as s:
            row = await s.get(db.BuilderSession, session_id)
            row.startup_planning_protocol = "builder-semantic-extract-v5"
            row.startup_planning_contract_digest = service.versions.get("builder-semantic-extract-v5").contract_digest()
            await s.commit()
        profile = {"profile_id": "local-standalone-generation-v1", "model_alias": "local-qwen", "harness": "mock",
            "config": {"data_class": "public", "tools": [], "local_generation": {
                "policy": "locked-local-chat-v1", "model_digest": "b" * 64}},
            "model_id": "locked-local-model", "revision": "c" * 40, "manifest_digest": "b" * 64}
        caps = {"protocol": "builder-planning-context-v1", "complete": False, "selection_is_authorization": False,
                "models": {"status": "verified_matches", "items": [profile]}}
        caps["context_digest"] = payload_digest(caps)
        return {"protocol": "builder-planning-context-response-v1", "session_id": sid,
            "tenant_id": op.tenant, "user_id": op.user, "agent_id": "agent-" + sid[:32], "version": "1",
            "baseline_revision": 0, "baseline_digest": payload_digest(None), "capabilities": caps, "complete": False}
    dispatched = []
    async def forbidden_extract(*args, **kwargs):
        dispatched.append(True)
        raise HTTPException(503, "Synthetic stop before real Runtime or model")
    monkeypatch.setattr(service, "_identity", identity)
    monkeypatch.setattr(service, "current_context", context)
    monkeypatch.setattr(runtime_adapter, "extract", forbidden_extract)
    response = env.c.post(f"/builder/semantic/sessions/{sid}/turns", headers=env.h,
        json={"request_id": "start-" + env.body["request_id"], "message": env.body["message"], "expected_revision": 0})
    assert response.status_code in {409, 503}
    assert dispatched == []


@pytest.mark.parametrize("kind", ["pin", "contract", "intent", "message"])
@pytest.mark.parametrize("after_claim", [False, True])
def test_confirmation_save_cas_binds_original_startup_pin_after_fresh_guard(integrated, kind, after_claim):  # noqa: F811
    env = integrated
    c, headers, op, sid, observed = env
    protocol = os.environ["CONSOLE_BUILDER_SEMANTIC_VERSION"]
    original_request = str(uuid4())
    message = '人设保持原文，模型local-qwen，执行器mock，配置{"tools":[],"extensions":{"null":null,"items":[false,1]}}'
    async def pin_original():
        async with db.SessionLocal() as s:
            row = await s.get(db.BuilderSession, sid)
            row.startup_request_id = original_request
            row.startup_message = message
            row.startup_input_digest = payload_digest({"request_id": original_request, "message": message,
                                                      "planning_protocol": protocol})
            row.startup_planning_protocol = protocol
            row.startup_planning_contract_digest = service.versions.get(protocol).contract_digest()
            await s.commit()
    c.portal.call(pin_original)
    planned = c.post(f"/builder/semantic/sessions/{sid}/turns", headers=headers,
        json={"request_id": "start-" + original_request, "message": message, "expected_revision": 0})
    assert planned.status_code == 200, planned.text
    turn = planned.json()["turn"]
    preview = turn["semantic_preview"]
    intent = c.post(f"/builder/semantic/sessions/{sid}/turns/{turn['id']}/intent-confirm", headers=headers,
        json={"request_id": uuid4().hex, **{k: preview[k] for k in (
            "preview_digest", "candidate_digest", "template_profile_digest")}})
    assert intent.status_code == 200, intent.text
    aid = intent.json()["action"]["id"]
    request = Request({"type": "http", "headers": [(b"x-ai-user-token", b"synthetic-user-token")]})
    async def check():
        guard = await service.validate_confirmation(sid, aid, request, op)
        async with db.SessionLocal() as s:
            if after_claim:
                row = await s.get(db.BuilderSession, sid)
                row.revision += 1
                action = await s.get(db.BuilderActionRecord, aid)
                action.state = "executing"
                await s.commit()
            assert await s.scalar(select(service.cas_predicate(guard, after_claim=after_claim))) is True
        changed = changed_fields(kind)
        if kind == "pin" and protocol == "builder-semantic-extract-v5":
            changed = {"startup_planning_protocol": "builder-semantic-extract-v6",
                       "startup_planning_contract_digest": service.versions.get("builder-semantic-extract-v6").contract_digest()}
        async with db.SessionLocal() as s:
            await s.execute(update(db.BuilderSession).where(db.BuilderSession.id == sid).values(**changed))
            await s.commit()
        async with db.SessionLocal() as s:
            assert await s.scalar(select(service.cas_predicate(guard, after_claim=after_claim))) is False
            action = await s.get(db.BuilderActionRecord, aid)
            assert action.state == ("executing" if after_claim else "pending") and action.result is None
    c.portal.call(check)
