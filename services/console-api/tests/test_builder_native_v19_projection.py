"""V19 exact private-result validation; old V16 projection suite separately covers ASGI."""


import pytest
from test_builder_managed_v12_callback_client import PINS as OLD_PINS
from test_builder_managed_v14_native_client import BODY, terminal

from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as proof
from console_api.auth import Operator, Role

PINS = {
    "planner_manifest_digest": "7ce293def6629910b82019a8441580939162ce3142a7659fd999d3890e163a54",
    "planner_resource_contract_digest": "80d0b27b8b7b129a8b6075cfc5d5be954c760d6b8dd460c2574cd23aba4872c1",
}
VERSION = "managed-builder-v19"
PROFILE = proof.PROFILES[VERSION]


def result():
    value = terminal()
    value["metadata"].update(agent_version=VERSION, planning_policy=PROFILE["policy"], **PINS, **PROFILE["pins"])
    value["result"]["evidence"].update(
        planning_policy=PROFILE["policy"],
        tool_catalog_version=PROFILE["catalog_version"],
        tool_catalog_digest=PROFILE["catalog_digest"],
        execution_choice_version=PROFILE["choice_version"],
        execution_choice_contract_digest=PROFILE["choice_digest"],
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


def test_v19_exact_new_protocol_and_guide_accept_old_v14_stays_old():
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
def test_v19_rejects_legacy_relabelled_or_tampered_proof(field, value):
    response = result()
    response["result"]["evidence"][field] = value
    with pytest.raises(ValueError):
        check(response)


@pytest.mark.parametrize(
    "field,value",
    [("execution_choice_version", "builder-observed-execution-choices-v5"), ("execution_choice_contract_digest", proof.CHOICE_DIGEST)],
)
def test_staged_choice_cannot_be_relabelled_legacy(field, value):
    value_body = result()
    value_body["result"]["evidence"][field] = value
    with pytest.raises(ValueError):
        check(value_body)
