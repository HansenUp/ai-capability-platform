"""Consumer projection and issued/unknown recovery; local engineering evidence only."""
from copy import deepcopy

import httpx
import pytest
from fastapi import HTTPException
from test_builder_confirmation_observation_v1 import ledger  # noqa: F401 - pytest fixture

from ai_contract import builder_human_sources_v1 as sources
from console_api import builder_semantic_runtime_v5 as consumer
from console_api import db
from console_api.auth import Operator, Role

OP = Operator("alice", "test", Role.ADMIN)
SID, TID = "s", "t"
RID, PARENT = "run_" + "d" * 20, "run_" + "a" * 20


def packet():
    expected = {"tenant_id": "test", "user_id": "alice", "session_id": SID, "turn_id": TID,
        "parent_run_id": PARENT, "action_id": "a", "payload_digest": "b" * 64,
        "candidate_digest": "c" * 64, "agent_id": "target", "version": "1"}
    return {"protocol": "builder-semantic-managed-start-v1", "run_id": RID,
        "binding": {"phase": "confirmation", "session_id": SID, "turn_id": TID, "confirmation": expected,
                    "bundle": {"scope": {"agent_revision": 0}}}}


def result(original):
    binding = original["binding"]
    return {"protocol": "builder-semantic-managed-result-v1", "run_id": original["run_id"],
        "agent_version": "semantic-builder-v5-confirmation", "phase": "confirmation", "session_id": SID,
        "turn_id": TID, "tenant_id": "test", "subject": "human:alice", "input_digest": sources.digest(binding),
        "state": "completed", "creates_run": True, "authorizes_actions": False,
        "result": {"protocol": "builder-confirmation-result-consumed-v1", "run_id": RID,
            "parent_run_id": PARENT, "action_id": "a", "observation_digest": "e" * 64, "saved_revision": 1,
            "same_run_resume": False, "authorizes_actions": False, "executes_actions": False}}


def test_exact_original_consumer_projection_is_accepted_without_mutation():
    original = packet()
    value = result(original)
    before = deepcopy((original, value))
    assert consumer.validate_consumer_result(value, original, OP) == value
    assert (original, value) == before


@pytest.mark.parametrize("key,bad", [("protocol", "other"), ("run_id", PARENT), ("input_digest", "f" * 64),
    ("session_id", "other"), ("turn_id", "other"), ("tenant_id", "other"), ("subject", "human:bob"),
    ("agent_version", "semantic-builder-v5-planning"), ("phase", "planning"), ("state", "working"),
    ("creates_run", False), ("authorizes_actions", True)])
def test_other_original_or_incomplete_runtime_response_is_not_completed(key, bad):
    original = packet()
    value = result(original)
    value[key] = bad
    with pytest.raises(HTTPException):
        consumer.validate_consumer_result(value, original, OP)


@pytest.mark.parametrize("key,bad", [("protocol", "other"), ("run_id", PARENT), ("parent_run_id", RID),
    ("action_id", "other"), ("same_run_resume", True), ("authorizes_actions", True), ("executes_actions", True),
    ("saved_revision", 0), ("saved_revision", True), ("saved_revision", 2)])
def test_consumed_result_must_match_parent_action_revision_and_flags(key, bad):
    original = packet()
    value = result(original)
    value["result"][key] = bad
    with pytest.raises(HTTPException):
        consumer.validate_consumer_result(value, original, OP)


@pytest.fixture
async def projection(ledger, monkeypatch):  # noqa: F811 - pytest fixture
    original = packet()
    monkeypatch.setattr(consumer.db, "SessionLocal", ledger.factory)
    monkeypatch.setattr(consumer, "_token", lambda request: "synthetic")
    async def original_packet(sid, tid, request, op):
        assert (sid, tid, op) == (SID, TID, OP)
        return deepcopy(original)
    monkeypatch.setattr(consumer, "consumer_packet", original_packet)
    return ledger, original


async def test_lost_start_response_is_persisted_issued_and_get_never_starts_again(projection, monkeypatch):
    stored, original = projection
    calls = []
    async def unavailable(data, token, op, **kwargs):
        calls.append((deepcopy(data), kwargs.get("path", "/v1/builder/semantic-managed-runs")))
        raise httpx.ReadTimeout("synthetic lost response")
    monkeypatch.setattr(consumer, "rpc", unavailable)
    with pytest.raises(httpx.ReadTimeout):
        await consumer.consume_confirmation(SID, TID, object(), OP)
    async with stored.factory() as s:
        turn = await s.get(db.BuilderConversationTurn, TID)
        receipt = turn.input[consumer.CONSUMER_KEY]
        assert receipt["state"] == "issued" and receipt["packet"] == original and receipt["result"] is None
    with pytest.raises(HTTPException) as error:
        await consumer.consume_confirmation(SID, TID, object(), OP)
    assert error.value.status_code == 409 and len(calls) == 1
    view = await consumer.inspect_confirmation(SID, TID, object(), OP)
    assert view["state"] == "unknown" and view["request_issued"] is True and view["retry_automatically"] is False
    assert len(calls) == 2 and calls[-1][1].endswith("/inspect")
    assert calls[-1][0]["run_id"] == original["run_id"]


async def test_not_started_get_does_not_dispatch_any_rpc(projection, monkeypatch):
    async def forbidden(*args, **kwargs):
        raise AssertionError("A not-started read must not admit a Run")
    monkeypatch.setattr(consumer, "rpc", forbidden)
    view = await consumer.inspect_confirmation(SID, TID, object(), OP)
    assert view["state"] == "not_started" and view["request_issued"] is False


@pytest.mark.parametrize("status", [401, 403])
async def test_issued_inspect_does_not_mask_identity_revocation_as_unknown(projection, monkeypatch, status):
    stored, original = projection
    async with stored.factory() as s:
        turn = await s.get(db.BuilderConversationTurn, TID)
        turn.input = {**turn.input, consumer.CONSUMER_KEY: {"packet": original,
            "request_digest": sources.digest(original), "state": "issued", "result": None}}
        await s.commit()
    async def refused(*args, **kwargs):
        raise HTTPException(status, "synthetic revoked")
    monkeypatch.setattr(consumer, "rpc", refused)
    with pytest.raises(HTTPException) as error:
        await consumer.inspect_confirmation(SID, TID, object(), OP)
    assert error.value.status_code == status


async def test_completed_response_with_raced_receipt_does_not_claim_persisted_completion(projection, monkeypatch):
    stored, original = projection
    async def completed_after_change(*args, **kwargs):
        async with stored.factory() as s:
            turn = await s.get(db.BuilderConversationTurn, TID)
            turn.input = {**turn.input, "concurrent_change": True}
            await s.commit()
        return result(original)
    monkeypatch.setattr(consumer, "rpc", completed_after_change)
    with pytest.raises(HTTPException) as error:
        await consumer.consume_confirmation(SID, TID, object(), OP)
    assert error.value.status_code == 409
    async with stored.factory() as s:
        turn = await s.get(db.BuilderConversationTurn, TID)
        assert turn.input[consumer.CONSUMER_KEY]["state"] == "issued"
