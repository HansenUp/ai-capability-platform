"""V17 real ASGI/SQLite with signed synthetic control: not physical-model proof."""

from copy import deepcopy

import httpx
import pytest
from sqlalchemy import func, select
from test_builder_native_v16_projection import PINS, make_flow

from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as native
from console_api import db

VERSION = "managed-builder-v17"
PROFILE = native.PROFILES[VERSION]


@pytest.fixture
def flow(c, monkeypatch):
    f = make_flow(c, monkeypatch, VERSION, PROFILE["policy"])

    async def seed():
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, f["tid"])
            value = deepcopy(turn.input)
            value["managed_run"].update(PINS | PROFILE["pins"])
            turn.input = value
            await session.commit()

    c.portal.call(seed)
    original = client.control

    async def control(kind, *args, **kwargs):
        value = await original(kind, *args, **kwargs)
        value["metadata"].update(PINS | PROFILE["pins"])
        if f["state"].get("output_mutate"):
            f["state"]["output_mutate"](value)
        if f["state"].get("drop_kind") == kind:
            raise httpx.ReadTimeout("synthetic receipt loss after signed private control")
        return value

    monkeypatch.setattr(client, "control", control)
    f["url"] = f"/builder/sessions/{f['sid']}/conversation/{f['tid']}/stop-recovery"

    def preview():
        return c.get(f["url"], headers=f["h"])

    def stop(value, **changes):
        return c.post(
            f["url"],
            headers=f["h"],
            json={"confirmed": True, "run_id": f["rid"], "definition_digest": "a" * 64, "basis_digest": value["basis_digest"], **changes},
        )

    def counts():
        async def read():
            async with db.SessionLocal() as session:
                turns = await session.scalar(
                    select(func.count()).select_from(db.BuilderConversationTurn).where(db.BuilderConversationTurn.session_id == f["sid"])
                )
                actions = await session.scalar(
                    select(func.count()).select_from(db.BuilderActionRecord).where(db.BuilderActionRecord.session_id == f["sid"])
                )
                target = await session.get(db.BuilderSession, f["sid"])
                return turns, actions, target.pending_action_id

        return c.portal.call(read)

    f.update(preview=preview, stop=stop, counts=counts)
    return f


def test_v17_explicit_stop_preview_confirm_replay_same_original_run_only(flow):
    f = flow
    f["c"].portal.call(f["change"], "cancelled")
    before = f["counts"]()
    response = f["preview"]()
    assert response.status_code == 200, response.text
    value = response.json()
    scope = value["scope"]
    assert scope["agent_version"] == VERSION and scope["planning_policy"] == PROFILE["policy"]
    for key, expected in (PINS | PROFILE["pins"]).items():
        assert scope[key] == expected
    assert client.bound_resource(scope) == PINS
    # Source-only parser requires actual stored input digest too.
    from test_builder_managed_v14_native_client import BODY

    from console_api.builder_contracts import payload_digest

    assert client.bound_native(scope | {"planner_input_digest": payload_digest(BODY)}) == PROFILE["pins"]
    assert value["eligible"] is True
    stopped = f["stop"](value)
    assert stopped.status_code == 200, stopped.text
    result = stopped.json()
    assert result["runtime_state"] == "canceled" and result["scope"] == scope
    assert result["stop_requested"] is True and result["inference_physically_stopped"] is False
    assert result["authorizes_new_run"] is False
    replay = f["stop"](value)
    assert replay.status_code == 200 and replay.json()["idempotent_terminal"] is True
    assert f["controls"] == ["inspect", "inspect", "cancel", "inspect"]
    assert f["counts"]() == before == (1, 0, None)
    assert f["stored"]()["turn_state"] == "cancelled"


def test_unknown_turn_is_not_silently_relabelled_cancelled_or_restarted(flow):
    f = flow
    f["c"].portal.call(f["change"], "unknown")
    r = f["preview"]()
    assert r.status_code == 409
    assert f["controls"] == [] and f["counts"]() == (1, 0, None)


@pytest.mark.parametrize("kind", ["inspect", "cancel"])
def test_unknown_original_runtime_control_no_automatic_retry_or_physical_claim(flow, kind):
    f = flow
    f["c"].portal.call(f["change"], "cancelled")
    preview = f["preview"]().json()
    f["state"]["drop_kind"] = kind
    r = f["stop"](preview)
    assert r.status_code == 200, r.text
    value = r.json()
    assert value["status"] == "unknown" and value["runtime_state"] is None and value["eligible"] is False
    assert value["authorizes_new_run"] is False and value["inference_physically_stopped"] is False
    assert f["controls"].count("cancel") == (1 if kind == "cancel" else 0)
    assert f["counts"]() == (1, 0, None)


@pytest.mark.parametrize("key", list(PINS | PROFILE["pins"]))
def test_each_resource_and_native_pin_is_verified_before_any_cancel(flow, key):
    f = flow
    f["c"].portal.call(f["change"], "cancelled")
    f["state"]["output_mutate"] = lambda value: value["metadata"].__setitem__(key, "wrong")
    r = f["preview"]()
    assert r.status_code == 503, r.text
    assert f["controls"] == ["inspect"] and f["counts"]() == (1, 0, None)


@pytest.mark.parametrize("field", ["run", "definition", "version", "subject", "input"])
def test_original_scope_binding_tamper_rejected_without_cancel(flow, field):
    f = flow
    f["c"].portal.call(f["change"], "cancelled")

    def mutate(value):
        if field == "run":
            value["managed_run"]["run_id"] = "run_foreign"
        elif field == "definition":
            value["metadata"]["definition_digest"] = "f" * 64
        elif field == "version":
            value["managed_run"]["version"] = "managed-builder-v16"
        elif field == "subject":
            value["metadata"]["subject"] = "human:other"
        else:
            value["metadata"]["input_digest"] = "f" * 64

    f["state"]["output_mutate"] = mutate
    assert f["preview"]().status_code == 503
    assert f["controls"] == ["inspect"] and f["counts"]() == (1, 0, None)


def test_wrong_human_or_overridden_run_never_dispatches_control(flow):
    f = flow
    f["c"].portal.call(f["change"], "cancelled")
    assert f["c"].get(f["url"], headers=f["h"] | {"X-Console-User": "bob"}).status_code == 403
    assert f["c"].get(f["url"] + "?run_id=run_foreign", headers=f["h"]).status_code == 400
    assert f["controls"] == []
    value = f["preview"]().json()
    r = f["stop"](value, run_id="run_foreign")
    assert r.status_code == 409
    assert f["controls"] == ["inspect"] and f["counts"]() == (1, 0, None)
