from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from console_api import builder_confirmation_observation_v1 as subject
from console_api import db
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest

RID = "run_" + "a" * 20
OP = Operator("alice", "test", Role.ADMIN)


@pytest.fixture
async def ledger(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [x.__table__ for x in (db.Agent, db.AgentVersion, db.UserAgent, db.BuilderSession,
                                   db.BuilderActionRecord, db.BuilderConversationTurn)]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: db.Base.metadata.create_all(c, tables=tables))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    draft = {"system_prompt": "exact", "model_alias": "local-qwen", "harness": "mock", "config": {"tools": []}}
    payload = {"tenant_id": "test", "user_id": "alice", "call": {"action": "save_draft",
        "request_id": "conversation-t", "agent_id": "target", "version": "1", "expected_revision": 0,
        "arguments": draft}}
    async with factory() as s:
        s.add_all([db.Agent(tenant_id="test", agent_id="target", created_by="alice"),
            db.UserAgent(tenant_id="test", user="alice", agent_id="target"),
            db.AgentVersion(tenant_id="test", agent_id="target", version="1", **draft),
            db.BuilderSession(id="s", tenant_id="test", user_id="alice", agent_id="target", version="1"),
            db.BuilderConversationTurn(id="t", session_id="s", tenant_id="test", user_id="alice", request_id="request",
                input={"managed_run": {"run_id": RID}}, input_digest="b" * 64, state="completed",
                result={"proposal_action_id": "a"}),
            db.BuilderActionRecord(id="a", session_id="s", tenant_id="test", user_id="alice",
                request_id="conversation-t", payload=payload, payload_digest=payload_digest(payload), state="completed",
                result={**draft, "tenant": "test", "agent_id": "target", "version": "1", "revision": 1, "status": "draft"},
                expires_at=datetime.now(UTC)+timedelta(minutes=10))])
        await s.commit()
    calls = []
    async def identity(token, op):
        calls.append(op.user)
    monkeypatch.setattr(subject, "_identity", identity)
    monkeypatch.setattr(subject, "_token", lambda request: "synthetic")
    yield SimpleNamespace(factory=factory, digest=payload_digest(payload), calls=calls)
    await engine.dispose()


async def read(ledger, **changes):
    return await subject.observe("s", "a", "t", request=object(), op=changes.pop("op", OP),
        expected_payload_digest=changes.pop("digest", ledger.digest), expected_parent_run_id=changes.pop("run", RID),
        session_factory=ledger.factory, **changes)


async def test_completed_original_result_is_read_only_no_execution_permission(ledger):
    result = await read(ledger)
    assert result["state"] == "completed" and result["saved_revision"] == 1
    assert result["authorizes_actions"] is False and result["executes_actions"] is False
    assert ledger.calls == ["alice", "alice"]
    async with ledger.factory() as s:
        assert (await s.get(db.BuilderActionRecord, "a")).state == "completed"
        assert len((await s.scalars(select(db.AgentVersion))).all()) == 1


@pytest.mark.parametrize("change", ["role", "tenant", "owner", "assignment", "digest", "run", "proposal", "target"])
async def test_original_source_and_current_access_cannot_be_substituted(ledger, change):
    args = {}
    if change == "role":
        args["op"] = Operator("alice", "test", Role.USER)
    elif change == "tenant":
        args["op"] = Operator("alice", "other", Role.ADMIN)
    elif change == "owner":
        args["op"] = Operator("bob", "test", Role.ADMIN)
    elif change == "digest":
        args["digest"] = "c" * 64
    elif change == "run":
        args["run"] = "run_" + "c" * 20
    else:
        async with ledger.factory() as s:
            if change == "assignment":
                assignment = await s.scalar(select(db.UserAgent))
                await s.delete(assignment)
            elif change == "proposal":
                turn = await s.get(db.BuilderConversationTurn, "t")
                turn.result = {"proposal_action_id": "other"}
            else:
                target = await s.scalar(select(db.AgentVersion))
                target.system_prompt = "changed"
            await s.commit()
    if change == "target":
        assert (await read(ledger))["state"] == "conflict"
    else:
        with pytest.raises(HTTPException):
            await read(ledger, **args)


@pytest.mark.parametrize("state", ["pending", "canceled", "failed", "unknown", "executing"])
async def test_noncompleted_action_never_becomes_saved(ledger, state):
    async with ledger.factory() as s:
        action = await s.get(db.BuilderActionRecord, "a")
        action.state = state
        action.result = None
        owner = await s.get(db.BuilderSession, "s")
        owner.pending_action_id = "a"
        await s.commit()
    result = await read(ledger)
    assert result["state"] != "completed" and result["saved_revision"] is None


@pytest.mark.parametrize("mutation", ["target", "action", "turn", "assignment"])
async def test_changes_during_second_identity_refresh_cannot_disclose_old_completion(ledger, monkeypatch, mutation):
    count = 0
    async def identity(token, op):
        nonlocal count
        count += 1
        if count != 2:
            return
        async with ledger.factory() as s:
            if mutation == "target":
                target = await s.scalar(select(db.AgentVersion))
                target.system_prompt = "concurrent-save"
            elif mutation == "action":
                action = await s.get(db.BuilderActionRecord, "a")
                action.state = "canceled"
            elif mutation == "turn":
                turn = await s.get(db.BuilderConversationTurn, "t")
                turn.result = {"proposal_action_id": "other"}
            else:
                assignment = await s.scalar(select(db.UserAgent))
                await s.delete(assignment)
            await s.commit()
    monkeypatch.setattr(subject, "_identity", identity)
    if mutation == "target":
        result = await read(ledger)
        assert result["state"] == "conflict" and result["saved_revision"] is None
    else:
        with pytest.raises(HTTPException):
            await read(ledger)


@pytest.fixture(params=["builder-semantic-extract-v5", "builder-semantic-extract-v6", "builder-semantic-extract-v7",
                                     "builder-semantic-extract-v8",
                                     "builder-semantic-extract-v9"])
async def semantic_ledger(ledger, monkeypatch, request):
    from console_api import builder_semantic_versions_v1 as versions
    contract = "e" * 64
    protocol = request.param
    monkeypatch.setattr(versions, "of_turn", lambda original: SimpleNamespace(
        PROTOCOL=protocol, contract_digest=lambda: contract))
    async with ledger.factory() as s:
        action = await s.get(db.BuilderActionRecord, "a")
        turn = await s.get(db.BuilderConversationTurn, "t")
        payload = dict(action.payload)
        payload["call"] = {**payload["call"], "request_id": "semantic-t"}
        candidate = payload["call"]["arguments"]
        bundle = {"synthetic": "original-source"}
        parent = {"protocol": "builder-semantic-managed-parent-v1", "run_id": RID,
            "semantic_contract_digest": contract, "source_bundle_digest": payload_digest(bundle),
            "candidate_digest": payload_digest(candidate)}
        preview = {"extract_protocol": protocol, "binding": {"protocol": protocol},
            "semantic_contract_digest": contract, "source_bundle": bundle, "candidate": candidate,
            "candidate_digest": payload_digest(candidate)}
        preview["preview_digest"] = payload_digest(preview)
        witness = {"protocol": "builder-semantic-human-intent-witness-v1", "semantic_managed_parent_v1": parent,
            "preview": preview, "turn_id": "t", "human_intent_confirmed": True, "source_bundle": bundle,
            "human": {"tenant_id": "test", "user_id": "alice"}, "candidate": candidate}
        witness["witness_digest"] = payload_digest(witness)
        payload["semantic_intent_witness_v1"] = witness
        action.request_id = "semantic-t"
        action.payload = payload
        action.payload_digest = payload_digest(payload)
        turn.input = {"semantic_extract_protocol": protocol,
            "semantic_preview_v1": preview, "semantic_managed_parent_v1": parent}
        turn.result = {"action_id": "a"}
        await s.commit()
        ledger.digest = action.payload_digest
    return ledger


async def test_explicit_semantic_version_uses_own_action_and_true_parent_binding(semantic_ledger):
    assert (await read(semantic_ledger))["state"] == "completed"


@pytest.mark.parametrize("mutation", ["parent_missing", "parent_run", "source", "candidate", "witness", "legacy", "action"])
async def test_semantic_branch_does_not_accept_legacy_or_rebound_origin(semantic_ledger, mutation):
    from copy import deepcopy
    async with semantic_ledger.factory() as s:
        turn = await s.get(db.BuilderConversationTurn, "t")
        original = deepcopy(turn.input)
        if mutation == "parent_missing":
            original.pop("semantic_managed_parent_v1")
        elif mutation in {"parent_run", "source", "candidate"}:
            key = {"parent_run": "run_id", "source": "source_bundle_digest", "candidate": "candidate_digest"}[mutation]
            original["semantic_managed_parent_v1"][key] = "changed"
        elif mutation == "legacy":
            original["semantic_extract_protocol"] = "builder-semantic-extract-v4"
        elif mutation == "action":
            turn.result = {"action_id": "other"}
        else:
            action = await s.get(db.BuilderActionRecord, "a")
            payload = deepcopy(action.payload)
            payload["semantic_intent_witness_v1"]["semantic_managed_parent_v1"]["run_id"] = "changed"
            action.payload = payload
            action.payload_digest = payload_digest(payload)
            semantic_ledger.digest = action.payload_digest
        turn.input = original
        await s.commit()
    with pytest.raises(HTTPException):
        await read(semantic_ledger)
