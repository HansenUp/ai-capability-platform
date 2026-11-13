"""Actual cancelled-stop ASGI source guard across registered native versions.

Private Runtime responses are controlled engineering transport, not physical model
stop evidence. No live service/model/tokenizer and no mutation of production code.
"""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy.orm.attributes import flag_modified
from test_builder_cancelled_stop import flow as original_flow

from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as native
from console_api import db
from console_api.builder_contracts import payload_digest

VERSIONS = ["managed-builder-v21", "managed-builder-v22", "managed-builder-v24", "managed-builder-v25"]


@pytest.fixture(params=VERSIONS)
def source(c, monkeypatch, request):
    version = request.param
    policy = client._PROFILE_POLICIES[version]
    value = original_flow.__wrapped__(c, monkeypatch, SimpleNamespace(param=(version, policy)))
    _, _, _, tid, _, state, _, _, _, _ = value
    pins = native.PROFILES[version]["pins"]

    async def seed():
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, tid)
            original = deepcopy(turn.input)
            original["managed_run"].update(**pins, planner_input_digest=payload_digest(original["planner_input"]))
            turn.input = original
            flag_modified(turn, "input")
            await session.commit()

    c.portal.call(seed)
    state["mutate"] = lambda response: response["metadata"].update(pins)
    return version, value


def test_registered_native_original_source_can_read_same_run_stop_preview(source):
    version, flow = source
    c, headers, _, _, rid, _, controls, path, _, _ = flow
    response = c.get(path, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["eligible"] is True and body["status"] == "verified_current_read"
    assert body["scope"]["agent_version"] == version and body["scope"]["run_id"] == rid
    assert controls == ["inspect"] and body["inference_physically_stopped"] is False


@pytest.mark.parametrize("mutation", ["stored_digest", "actual_source"])
def test_native_stored_actual_source_digest_mismatch_rejected_before_private_rpc(source, mutation):
    _, flow = source
    c, headers, _, tid, _, _, controls, path, _, _ = flow

    async def change():
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, tid)
            current = deepcopy(turn.input)
            if mutation == "stored_digest":
                current["managed_run"]["planner_input_digest"] = "0" * 64
            else:
                current["planner_input"]["message"] += " changed original"
            turn.input = current
            flag_modified(turn, "input")
            await session.commit()

    c.portal.call(change)
    response = c.get(path, headers=headers)
    assert response.status_code == 409
    assert controls == []


def test_unknown_native_profile_cannot_bypass_source_guard(source):
    _, flow = source
    c, headers, _, tid, _, _, controls, path, _, _ = flow

    async def change():
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, tid)
            current = deepcopy(turn.input)
            current["managed_run"].update(agent_version="managed-builder-v999", planning_policy="builder-managed-staged-decision-v999")
            turn.input = current
            flag_modified(turn, "input")
            await session.commit()

    c.portal.call(change)
    assert c.get(path, headers=headers).status_code == 409
    assert controls == []
