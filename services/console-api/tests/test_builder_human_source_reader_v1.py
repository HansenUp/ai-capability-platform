"""Actual SQLite rows and current owned source reads; no model/API dispatch."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from ai_contract import builder_human_sources_v1 as sources
from console_api import builder_human_source_reader_v1 as reader
from console_api import db
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest


@pytest.fixture
def owned(c):
    op = Operator("alice", "source-reader-synthetic", Role.ADMIN)
    sid, tid = uuid4().hex, uuid4().hex

    async def seed():
        async with db.SessionLocal() as s:
            target = db.BuilderSession(
                id=sid, tenant_id=op.tenant, user_id=op.user, agent_id="source-target", version="1", revision=2, pending_action_id=None
            )
            s.add(target)
            stamp = datetime.now(UTC)
            for index, turn_id in enumerate([sid + "-prior", tid], 1):
                intent = {
                    "request_id": f"original-{index}",
                    "message": "原完整人类消息" if index == 1 else "原完整人类回复",
                    "expected_revision": 0,
                    "planning_mode": "managed-runtime-v1",
                }
                source_scope = reader.source_scope_for_creation(target, None, claimed_session_revision=index)
                value = {**intent, "baseline": None, "source_scope": source_scope}
                s.add(
                    db.BuilderConversationTurn(
                        id=turn_id,
                        session_id=sid,
                        tenant_id=op.tenant,
                        user_id=op.user,
                        request_id=intent["request_id"],
                        input=value,
                        input_digest=payload_digest(intent),
                        state="completed" if index == 1 else "planning",
                        result={"decision": "clarify", "question": "请补充执行模式。"} if index == 1 else None,
                        created_at=stamp + timedelta(seconds=index),
                        updated_at=stamp + timedelta(seconds=index),
                    )
                )
            await s.commit()

    c.portal.call(seed)

    async def read():
        async with db.SessionLocal() as s:
            return await reader.read_source_bundle(s, sid, tid, op)

    async def change(kind):
        async with db.SessionLocal() as s:
            target = await s.get(db.BuilderSession, sid)
            prior = await s.get(db.BuilderConversationTurn, sid + "-prior")
            current = await s.get(db.BuilderConversationTurn, tid)
            value = deepcopy(prior.input)
            if kind == "legacy":
                value.pop("source_scope")
            elif kind == "foreign_scope":
                value["source_scope"]["agent_id"] = "other-target"
            elif kind == "typed_revision":
                value["source_scope"]["session_revision"] = True
            elif kind == "typed_agent_revision":
                value["source_scope"]["agent_revision"] = False
            elif kind == "message":
                value["message"] += " changed"
            elif kind == "fingerprint":
                prior.input_digest = "f" * 64
            elif kind == "baseline":
                value["baseline"] = {
                    "agent_id": "source-target",
                    "version": "1",
                    "revision": 1,
                    "system_prompt": "changed",
                    "model_alias": "default-chat",
                    "harness": None,
                    "config": {"tools": []},
                }
            elif kind == "foreign_row":
                prior.user_id = "bob"
            elif kind == "unknown":
                prior.state = "unknown"
            elif kind == "pending":
                target.pending_action_id = "existing-action"
            elif kind == "current_revision":
                target.revision += 1
            elif kind == "assistant":
                prior.result = {"decision": "clarify", "question": "另一完整问题"}
            elif kind == "target":
                target.agent_id = "new-target"
            elif kind == "current_complete":
                current.state = "completed"
            else:
                raise AssertionError(kind)
            prior.input = value
            flag_modified(prior, "input")
            await s.commit()
            if kind in {"typed_revision", "typed_agent_revision"}:
                await s.refresh(prior)
                key = "session_revision" if kind == "typed_revision" else "agent_revision"
                assert type(prior.input["source_scope"][key]) is bool

    return sid, tid, op, read, change


def test_actual_sqlite_current_owned_all_history_and_original_fingerprint(c, owned):
    sid, tid, op, read, _ = owned
    result = c.portal.call(read)
    assert result["scope"] == {
        "tenant_id": op.tenant,
        "user_id": op.user,
        "session_id": sid,
        "agent_id": "source-target",
        "version": "1",
        "session_revision": 2,
        "agent_revision": 0,
        "baseline_digest": payload_digest(None),
    }
    assert result["current_turn_id"] == tid
    assert result["eligible_human_turn_ids"] == [sid + "-prior", tid]
    assert result["turns"][0]["message"] == "原完整人类消息"
    assert result["turns"][0]["assistant_result"] == {"decision": "clarify", "question": "请补充执行模式。"}
    assert result["turns"][0]["session_revision"] == 1  # never backfilled to current 2


@pytest.mark.parametrize(
    "kind",
    [
        "legacy",
        "foreign_scope",
        "typed_revision",
        "typed_agent_revision",
        "message",
        "fingerprint",
        "baseline",
        "foreign_row",
        "unknown",
        "pending",
        "current_revision",
        "target",
        "current_complete",
    ],
)
def test_malformed_stale_foreign_or_unresolved_original_rows_rejected_without_repair(c, owned, kind):
    _, _, _, read, change = owned
    c.portal.call(change, kind)
    with pytest.raises(HTTPException) as exc:
        c.portal.call(read)
    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "BUILDER_HUMAN_SOURCE_UNAVAILABLE"
    assert exc.value.detail["no_effect"] is False
    assert "原完整" not in str(exc.value.detail)


def test_foreign_operator_cannot_read_owned_bundle(c, owned):
    sid, tid, op, *_ = owned

    async def foreign():
        async with db.SessionLocal() as s:
            return await reader.read_source_bundle(s, sid, tid, Operator("bob", op.tenant, Role.ADMIN))

    with pytest.raises(HTTPException) as exc:
        c.portal.call(foreign)
    assert exc.value.status_code == 404


@pytest.mark.parametrize("kind", ["assistant", "current_revision", "target"])
def test_fresh_recheck_after_await_does_not_trust_earlier_digest(c, owned, kind):
    sid, tid, op, read, change = owned
    initial = c.portal.call(read)
    c.portal.call(change, kind)

    async def recheck():
        async with db.SessionLocal() as s:
            return await reader.recheck_source_bundle(initial, s, sid, tid, op)

    with pytest.raises(HTTPException) as exc:
        c.portal.call(recheck)
    assert exc.value.status_code == 409


def test_adding_server_metadata_does_not_rehash_original_human_intent(c, owned):
    _, tid, _, read, _ = owned
    before = c.portal.call(read)

    async def metadata():
        async with db.SessionLocal() as s:
            turn = await s.get(db.BuilderConversationTurn, tid)
            value = deepcopy(turn.input)
            value["managed_run"] = {"session_revision": 2, "run_id": "run_metadata"}
            turn.input = value
            await s.commit()

    c.portal.call(metadata)
    after = c.portal.call(read)
    assert before["bundle_digest"] == after["bundle_digest"]
    assert before["turns"][-1]["turn_input_digest"] == after["turns"][-1]["turn_input_digest"]


def test_all_owned_orm_history_not_legacy_four_turn_projection(c, owned):
    sid, tid, op, _, _ = owned

    async def many():
        async with db.SessionLocal() as s:
            target = await s.get(db.BuilderSession, sid)
            existing = list((await s.scalars(select(db.BuilderConversationTurn).where(db.BuilderConversationTurn.session_id == sid))).all())
            for row in existing:
                await s.delete(row)
            target.revision = 9
            stamp = datetime.now(UTC)
            for index in range(1, 10):
                request = {"request_id": f"full-{index}", "message": f"完整消息{index}", "expected_revision": 0}
                scope = reader.source_scope_for_creation(target, None, claimed_session_revision=index)
                s.add(
                    db.BuilderConversationTurn(
                        id=tid if index == 9 else f"prior-{index}",
                        session_id=sid,
                        tenant_id=op.tenant,
                        user_id=op.user,
                        request_id=request["request_id"],
                        input={**request, "baseline": None, "source_scope": scope},
                        input_digest=payload_digest(request),
                        state="planning" if index == 9 else "completed",
                        result=None if index == 9 else {"decision": "clarify", "question": "补充？"},
                        created_at=stamp + timedelta(seconds=index),
                        updated_at=stamp,
                    )
                )
            await s.commit()
        async with db.SessionLocal() as s:
            return await reader.read_source_bundle(s, sid, tid, op)

    result = c.portal.call(many)
    assert len(result["turns"]) == len(sources.source_catalog(result)["items"]) == 9


def test_source_scope_creation_is_detached_metadata_no_orm_mutation(c, owned):
    sid, _, _, _, _ = owned

    async def inspect():
        async with db.SessionLocal() as s:
            target = await s.get(db.BuilderSession, sid)
            before = target.revision
            value = reader.source_scope_for_creation(target, None, claimed_session_revision=3)
            assert target.revision == before and not s.dirty
            return value

    assert c.portal.call(inspect)["session_revision"] == 3


def test_late_owner_change_after_owned_query_is_rejected(c, owned, monkeypatch):
    sid, _, _, read, _ = owned
    original = reader.builder_sessions.target_baseline
    calls = 0

    async def changed(*args, **kwargs):
        nonlocal calls
        result = await original(*args, **kwargs)
        calls += 1
        if calls == 1:
            async with db.SessionLocal() as s:
                target = await s.get(db.BuilderSession, sid)
                target.user_id = "bob"
                await s.commit()
        return result

    monkeypatch.setattr(reader.builder_sessions, "target_baseline", changed)
    with pytest.raises(HTTPException) as exc:
        c.portal.call(read)
    assert exc.value.status_code == 404 and calls == 1


def test_creation_scope_binds_actual_baseline_full4_separately_from_revision(c, owned):
    sid, _, _, _, _ = owned
    baseline = {
        "agent_id": "source-target",
        "version": "1",
        "revision": 7,
        "status": "draft",
        "system_prompt": "实际草稿",
        "model_alias": "default-chat",
        "harness": None,
        "config": {"tools": [], "x_flags": {"enabled": False, "ratio": 1.0}},
    }

    async def inspect():
        async with db.SessionLocal() as s:
            target = await s.get(db.BuilderSession, sid)
            return reader.source_scope_for_creation(target, baseline, claimed_session_revision=3)

    value = c.portal.call(inspect)
    assert value["agent_revision"] == 7 and value["session_revision"] == 3
    assert value["baseline_digest"] == payload_digest({k: baseline[k] for k in reader.FULL4})
    assert value["baseline_digest"] != payload_digest(baseline)
