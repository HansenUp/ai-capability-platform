"""V16 exact profile/proof with real Console ASGI, SQLite and signed synthetic transport."""

from copy import deepcopy

import pytest
from test_builder_managed_v12_callback_client import PINS as OLD_PINS
from test_builder_managed_v14_native_client import BODY, terminal
from test_builder_native_v14_projection import make_flow

from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as proof
from console_api.auth import Operator, Role

PINS = {
    "planner_manifest_digest": "7ce293def6629910b82019a8441580939162ce3142a7659fd999d3890e163a54",
    "planner_resource_contract_digest": "80d0b27b8b7b129a8b6075cfc5d5be954c760d6b8dd460c2574cd23aba4872c1",
}
VERSION = "managed-builder-v16"
PROFILE = proof.PROFILES[VERSION]


def result():
    value = terminal()
    value["metadata"].update(agent_version=VERSION, planning_policy=PROFILE["policy"], **PINS, **PROFILE["pins"])
    value["result"]["evidence"].update(
        planning_policy=PROFILE["policy"],
        tool_catalog_version=PROFILE["catalog_version"],
        tool_catalog_digest=PROFILE["catalog_digest"],
        **PINS,
        **PROFILE["pins"],
    )
    return value


def check(value):
    return client.validate_result(
        value,
        "sid",
        "tid",
        "run_x",
        "a" * 64,
        BODY,
        Operator("alice", "tenant", Role.ADMIN),
        agent_version=VERSION,
        planning_policy=PROFILE["policy"],
        resource_pins=PINS,
        native_pins=PROFILE["pins"],
    )


def test_v16_exact_new_protocol_and_guide_accept_old_v14_stays_old():
    assert check(result())["decision"] == "propose"
    old = terminal()
    assert (
        client.validate_result(
            old,
            "sid",
            "tid",
            "run_x",
            "a" * 64,
            BODY,
            Operator("alice", "tenant", Role.ADMIN),
            agent_version=proof.VERSION,
            planning_policy=proof.POLICY,
            resource_pins=OLD_PINS,
            native_pins=proof.NATIVE_PINS,
        )["decision"]
        == "propose"
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("native_protocol", "builder-qwen-native-functions-v2"),
        ("tool_catalog_version", "builder-managed-tool-catalog-v11"),
        ("tool_catalog_digest", proof.CATALOG_DIGEST),
        ("planning_policy", proof.POLICY),
        ("raw_mapping_bound", False),
        ("native_schema_sampling", True),
    ],
)
def test_v16_rejects_legacy_relabelled_or_tampered_proof(field, value):
    response = result()
    response["result"]["evidence"][field] = value
    with pytest.raises(ValueError):
        check(response)


@pytest.fixture
def flow(c, monkeypatch):
    f = make_flow(c, monkeypatch, VERSION, PROFILE["policy"])
    from console_api import db

    async def update():
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, f["tid"])
            data = deepcopy(turn.input)
            data["managed_run"].update(PINS | PROFILE["pins"])
            turn.input = data
            await session.commit()

    c.portal.call(update)
    # The old fixture's response contains profile-derived metadata only for V14;
    # wrap actual signed private control, adding V16 actual static metadata.
    original = client.control

    async def current(*args, **kwargs):
        value = await original(*args, **kwargs)
        value["metadata"].update(PINS | PROFILE["pins"])
        return value

    monkeypatch.setattr(client, "control", current)
    return f


def test_v16_process_collect_proposal_and_stop_keep_same_original_scope(flow):
    f = flow
    response = f["c"].get(f"/builder/sessions/{f['sid']}/conversation/by-request/{f['request_id']}/managed-events", headers=f["h"])
    assert response.status_code == 200, response.text
    value = result()["result"]
    value["evidence"].update(tenant_id=f["h"]["X-Console-Tenant"], run_id=f["rid"])
    f["state"].update(runtime="completed", result=value)
    collected = f["c"].post(f"/builder/sessions/{f['sid']}/conversation/{f['tid']}/collect", headers=f["h"])
    assert collected.status_code == 200, collected.text
    assert f["stored"]()["actions"] == 1


def test_v16_cancelled_preview_binds_four_new_native_pins(flow):
    f = flow
    f["c"].portal.call(f["change"], "cancelled")
    url = f"/builder/sessions/{f['sid']}/conversation/{f['tid']}/stop-recovery"
    r = f["c"].get(url, headers=f["h"])
    assert r.status_code == 200, r.text
    assert r.json()["scope"]["native_protocol"] == "builder-qwen-native-functions-v3"
    stop = f["c"].post(
        url,
        headers=f["h"],
        json={"confirmed": True, "run_id": f["rid"], "definition_digest": "a" * 64, "basis_digest": r.json()["basis_digest"]},
    )
    assert stop.status_code == 200 and stop.json()["runtime_state"] == "canceled"


def test_v16_actualbody_change_blocks_process(flow):
    f = flow
    f["c"].portal.call(f["change"], None, True)
    r = f["c"].get(f"/builder/sessions/{f['sid']}/conversation/by-request/{f['request_id']}/managed-events", headers=f["h"])
    assert r.status_code == 503
