"""Real ASGI/SQLite terminal closure using signed synthetic private inspect only."""

from copy import deepcopy

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy.orm.attributes import flag_modified
from test_builder_native_v16_projection import PINS, make_flow

from console_api import builder_conversation as conversation
from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as native
from console_api import db

VERSION = "managed-builder-v17"
PROFILE = native.PROFILES[VERSION]
PREVIOUS = {
    "decision": "unavailable",
    "failure_code": "BUILDER_PLAN_UNAVAILABLE",
    "reason": "Original unknown retained",
    "typed": {"b": False, "n": 1, "empty": None},
}


@pytest.fixture
def flow(c, monkeypatch):
    f = make_flow(c, monkeypatch, VERSION, PROFILE["policy"])

    async def seed():
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, f["tid"])
            value = deepcopy(turn.input)
            value["managed_run"].update(PINS | PROFILE["pins"])
            turn.input, turn.state, turn.result = value, "unknown", deepcopy(PREVIOUS)
            await session.commit()

    c.portal.call(seed)
    f["state"]["runtime"] = "failed"
    original = client.control

    async def control(kind, *args, **kwargs):
        assert kind == "inspect", "terminal reconciliation must never cancel or start"
        value = await original(kind, *args, **kwargs)
        value["protocol"] = "managed-builder-run-response-v1"
        value["metadata"].update(PINS | PROFILE["pins"])
        if f["state"].get("mutate_output"):
            f["state"]["mutate_output"](value)
        if f["state"].get("late"):
            mutation = f["state"].pop("late")
            await mutation()
        if f["state"].get("drop"):
            raise httpx.ReadTimeout("synthetic inspect receipt lost")
        return value

    monkeypatch.setattr(client, "control", control)
    f["url"] = f"/builder/sessions/{f['sid']}/conversation/{f['tid']}/terminal-recovery"
    f["preview"] = lambda: c.get(f["url"], headers=f["h"])

    def confirm(preview, **overrides):
        proof = preview["proof"]
        return c.post(
            f["url"],
            headers=f["h"],
            json={"confirmed": True, "run_id": f["rid"], "definition_digest": "a" * 64, "basis_digest": proof["basis_digest"], **overrides},
        )

    f["confirm"] = confirm

    async def full_read():
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, f["tid"])
            return deepcopy(row.input), deepcopy(row.result), row.state

    f["full_read"] = lambda: c.portal.call(full_read)

    async def mutate(kind):
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, f["tid"])
            if kind == "input":
                value = deepcopy(row.input)
                value["planner_input"]["message"] += " changed"
                row.input = value
            elif kind == "typed":
                value = deepcopy(row.result)
                value["typed"]["n"] = True
                row.result = value
                flag_modified(row, "result")
            elif kind == "result":
                row.result = {"decision": "unavailable", "failure_code": "CHANGED"}
            elif kind == "revision":
                target = await session.get(db.BuilderSession, f["sid"])
                target.revision += 1
            await session.commit()

    f["mutate"] = mutate
    return f


@pytest.mark.parametrize("run_state,turn_state", [("failed", "failed"), ("canceled", "cancelled")])
def test_explicit_terminal_reconcile_same_original_preserves_unknown_result_and_input(flow, run_state, turn_state):
    f = flow
    f["state"]["runtime"] = run_state
    original_input, previous, _ = f["full_read"]()
    before = f["stored"]()
    preview = f["preview"]()
    assert preview.status_code == 200, preview.text
    assert preview.json()["status"] == "verified_current_read" and preview.json()["eligible"] is True
    response = f["confirm"](preview.json())
    assert response.status_code == 200, response.text
    assert response.json()["changed"] is True and response.json()["turn_state"] == turn_state
    current_input, result, actual_state = f["full_read"]()
    assert current_input == original_input and actual_state == turn_state
    assert result["decision"] == "unavailable" and "proposal_action_id" not in result
    assert result["terminal_recovery"]["previous_result"] == previous == PREVIOUS
    assert result["terminal_recovery"]["inference_physically_stopped"] is False
    assert f["stored"]()["actions"] == before["actions"] == 0 and f["stored"]()["pending"] is None
    controls = list(f["controls"])
    replay = f["confirm"](preview.json())
    assert replay.status_code == 200 and replay.json()["status"] == "already_closed" and replay.json()["changed"] is False
    assert f["controls"] == controls == ["inspect", "inspect"]
    assert f["full_read"]()[1] == result


@pytest.mark.parametrize("kind", ["working", "malformed", "pin", "foreign", "drop"])
def test_unverified_receipt_does_not_authorize_closure_or_new_run(flow, kind):
    f = flow
    if kind == "working":
        f["state"]["runtime"] = "working"
    if kind == "malformed":
        f["state"]["mutate_output"] = lambda v: v.pop("managed_run")
    if kind == "pin":
        f["state"]["mutate_output"] = lambda v: v["metadata"].__setitem__("native_protocol", "wrong")
    if kind == "foreign":
        f["state"]["mutate_output"] = lambda v: v["metadata"].__setitem__("subject", "human:other")
    if kind == "drop":
        f["state"]["drop"] = True
    response = f["preview"]()
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "unknown" and response.json()["eligible"] is False
    assert response.json()["proof"] is None
    assert f["full_read"]()[1:] == (PREVIOUS, "unknown")
    assert f["controls"] == ["inspect"] and f["stored"]()["actions"] == 0


@pytest.mark.parametrize("kind", ["input", "result", "revision", "typed"])
def test_late_current_source_mutation_fails_without_overwriting_original(flow, kind):
    f = flow
    preview = f["preview"]().json()

    async def late():
        await f["mutate"](kind)

    f["state"]["late"] = late
    response = f["confirm"](preview)
    assert response.status_code == 409, response.text
    assert f["full_read"]()[2] == "unknown" and f["stored"]()["actions"] == 0
    assert f["controls"] == ["inspect", "inspect"]


def test_late_identity_revocation_denies_closure(flow, monkeypatch):
    f = flow
    preview = f["preview"]().json()
    original = conversation.current_identity
    calls = 0

    async def identity(token, op):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise HTTPException(403, "synthetic revoked")
        await original(token, op)

    monkeypatch.setattr(conversation, "current_identity", identity)
    response = f["confirm"](preview)
    assert response.status_code == 403
    assert f["full_read"]()[1:] == (PREVIOUS, "unknown")


@pytest.mark.parametrize("confirmed", [False, 1, 1.0, "true", None])
def test_confirmation_is_exact_boolean_true_before_private_control(flow, confirmed):
    f = flow
    preview = f["preview"]().json()
    response = f["confirm"](preview, confirmed=confirmed)
    assert response.status_code == 422, response.text
    assert f["controls"] == ["inspect"] and f["full_read"]()[2] == "unknown"


def test_wrong_actor_or_original_reference_rejected_before_write(flow):
    f = flow
    assert f["c"].get(f["url"], headers=f["h"] | {"X-Console-User": "bob"}).status_code == 403
    preview = f["preview"]().json()
    assert f["confirm"](preview, run_id="run_foreign").status_code == 409
    assert f["c"].get(f["url"] + "?run_id=run_foreign", headers=f["h"]).status_code == 400
    assert f["controls"] == ["inspect"] and f["stored"]()["actions"] == 0


@pytest.mark.parametrize("kind", ["input", "result", "revision", "typed"])
def test_final_sql_cas_rejects_change_after_last_source_recheck(flow, monkeypatch, kind):
    from console_api import builder_managed_terminal_recovery_api as api

    f = flow
    preview = f["preview"]().json()
    original = api.recheck

    async def raced(*args, **kwargs):
        await original(*args, **kwargs)
        await f["mutate"](kind)

    monkeypatch.setattr(api, "recheck", raced)
    response = f["confirm"](preview)
    assert response.status_code == 409, response.text
    assert f["full_read"]()[2] == "unknown" and f["stored"]()["actions"] == 0


def test_revoked_target_business_assignment_does_not_block_own_run_governance(flow):
    from sqlalchemy import delete, select

    f = flow

    async def target_and_assignment():
        async with db.SessionLocal() as session:
            tenant = f["h"]["X-Console-Tenant"]
            session.add(db.Agent(tenant_id=tenant, agent_id="native-projection-target", created_by="alice"))
            session.add(
                db.AgentVersion(
                    tenant_id=tenant,
                    agent_id="native-projection-target",
                    version="1",
                    status="draft",
                    config={"unrelated_target_config": {"keep": True}},
                )
            )
            session.add(db.UserAgent(tenant_id=tenant, user="alice", agent_id="native-projection-target"))
            await session.commit()

    f["c"].portal.call(target_and_assignment)
    ordinary = f"/builder/sessions/{f['sid']}"
    assert f["c"].get(ordinary, headers=f["h"]).status_code == 200

    async def revoke():
        async with db.SessionLocal() as session:
            await session.execute(
                delete(db.UserAgent).where(db.UserAgent.tenant_id == f["h"]["X-Console-Tenant"], db.UserAgent.user == "alice")
            )
            await session.commit()

    f["c"].portal.call(revoke)
    assert f["c"].get(ordinary, headers=f["h"]).status_code == 403
    preview = f["preview"]()
    assert preview.status_code == 200 and preview.json()["eligible"] is True
    response = f["confirm"](preview.json())
    assert response.status_code == 200 and response.json()["status"] == "reconciled"

    async def intact_target():
        async with db.SessionLocal() as session:
            target = await session.scalar(
                select(db.AgentVersion).where(
                    db.AgentVersion.tenant_id == f["h"]["X-Console-Tenant"], db.AgentVersion.agent_id == "native-projection-target"
                )
            )
            return target.revision, target.status, target.config

    assert f["c"].portal.call(intact_target) == (1, "draft", {"unrelated_target_config": {"keep": True}})
    assert f["controls"] == ["inspect", "inspect"] and f["stored"]()["actions"] == 0


@pytest.mark.parametrize("change", [{"X-Console-Role": "USER"}, {"X-AI-User-Token": "revoked"}, {"X-Console-Tenant": "foreign"}])
def test_governance_still_requires_current_role_token_and_same_tenant(flow, change):
    f = flow
    response = f["c"].get(f["url"], headers=f["h"] | change)
    assert response.status_code == 403
    assert f["controls"] == [] and f["full_read"]()[2] == "unknown"
