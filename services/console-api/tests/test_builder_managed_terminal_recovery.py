"""Pure terminal proof/CAS basis tests. No HTTP, NLI, model, DB mutation or raw."""

from copy import deepcopy

import pytest

from console_api import builder_managed_native_proof as native
from console_api import builder_managed_terminal_recovery as recovery
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest

VERSION = "managed-builder-v17"
PROFILE = native.PROFILES[VERSION]
PINS = {
    "planner_manifest_digest": "7ce293def6629910b82019a8441580939162ce3142a7659fd999d3890e163a54",
    "planner_resource_contract_digest": "80d0b27b8b7b129a8b6075cfc5d5be954c760d6b8dd460c2574cd23aba4872c1",
    **PROFILE["pins"],
}


def fixture(state="failed"):
    op = Operator("alice", "synthetic", Role.ADMIN)
    original = {"message": "public generic requirement", "history": [], "baseline": None, "capabilities": None}
    binding = {
        "run_id": "run_" + "a" * 32,
        "definition_digest": "d" * 64,
        "agent_version": VERSION,
        "planning_policy": PROFILE["policy"],
        "session_revision": 1,
        "baseline_digest": payload_digest(None),
        "planner_input_digest": payload_digest(original),
        **PINS,
    }
    source = {
        "tenant_id": op.tenant,
        "user_id": op.user,
        "session_id": "b" * 32,
        "turn_id": "c" * 32,
        "agent_id": "owned-target",
        "version": "1",
        "session_revision": 1,
        "pending_action_id": None,
        "turn_state": "unknown",
        "turn_input": {"managed_run": binding, "planner_input": original},
        "turn_input_digest": "e" * 64,
        "turn_result_digest": payload_digest({"decision": "unavailable", "failure_code": "BUILDER_PLAN_UNAVAILABLE"}),
    }
    value = {
        "protocol": "managed-builder-run-response-v1",
        "run_id": binding["run_id"],
        "session_id": source["session_id"],
        "turn_id": source["turn_id"],
        "state": state,
        "complete": True,
        "result": None,
        "managed_run": {
            "run_id": binding["run_id"],
            "agent_id": "platform-builder-synthetic",
            "version": VERSION,
            "definition_digest": binding["definition_digest"],
            "state": state,
            "last_seq": 17,
        },
        "metadata": {
            "tenant_id": op.tenant,
            "subject": "human:" + op.user,
            "definition_digest": binding["definition_digest"],
            "input_digest": binding["planner_input_digest"],
            "agent_version": VERSION,
            "planning_policy": PROFILE["policy"],
            **PINS,
        },
    }
    return source, value, op


def body(preview):
    return {
        "confirmed": True,
        "run_id": preview["scope"]["run_id"],
        "definition_digest": preview["scope"]["definition_digest"],
        "basis_digest": preview["basis_digest"],
    }


@pytest.mark.parametrize("state,turn", [("failed", "failed"), ("canceled", "cancelled")])
def test_verified_same_run_maps_only_terminal_failure_not_proposal_or_new_run(state, turn):
    source, value, op = fixture(state)
    frozen = deepcopy((source, value))
    preview = recovery.verified_terminal(source, value, op)
    assert preview["runtime_state"] == state and preview["turn_state"] == turn
    assert preview["result"]["decision"] == "unavailable"
    assert preview["result"]["failure_code"] == "BUILDER_MANAGED_LOOP_FAILED"
    assert "draft" not in preview["result"] and "proposal_action_id" not in preview["result"]
    assert preview["authorizes_new_run"] is False and preview["executes_actions"] is False
    assert preview["inference_physically_stopped"] is False
    assert recovery.validate_confirmation(body(preview), preview) == preview
    assert (source, value) == frozen
    assert "turn_input" not in preview and "planner_input" not in preview


@pytest.mark.parametrize("state", ["working", "submitted", "completed", "unknown", None])
def test_non_failed_terminal_or_unknown_is_not_failure_or_no_effect_proof(state):
    source, value, op = fixture()
    value["state"] = value["managed_run"]["state"] = state
    with pytest.raises(ValueError):
        recovery.verified_terminal(source, value, op)


@pytest.mark.parametrize("key", list(PINS))
def test_every_resource_and_native_pin_is_current_bound_not_optional(key):
    source, value, op = fixture()
    value["metadata"][key] = "wrong"
    with pytest.raises(ValueError):
        recovery.verified_terminal(source, value, op)


@pytest.mark.parametrize("key", ["tenant_id", "subject", "definition_digest", "input_digest", "agent_version", "planning_policy"])
def test_metadata_owner_input_definition_version_strictly_matches(key):
    source, value, op = fixture()
    value["metadata"][key] = "foreign"
    with pytest.raises(ValueError):
        recovery.verified_terminal(source, value, op)


@pytest.mark.parametrize(
    "where,key",
    [
        ("top", "run_id"),
        ("top", "turn_id"),
        ("top", "session_id"),
        ("managed", "run_id"),
        ("managed", "definition_digest"),
        ("managed", "version"),
    ],
)
def test_same_original_run_and_scope_cannot_be_replaced(where, key):
    source, value, op = fixture()
    (value if where == "top" else value["managed_run"])[key] = "foreign"
    with pytest.raises(ValueError):
        recovery.verified_terminal(source, value, op)


@pytest.mark.parametrize("mutation", ["complete_int", "lastseq_bool", "revision_bool", "actual_input", "result_propose"])
def test_typed_alias_malformed_or_changed_actual_input_rejected(mutation):
    source, value, op = fixture()
    if mutation == "complete_int":
        value["complete"] = 1
    if mutation == "lastseq_bool":
        value["managed_run"]["last_seq"] = True
    if mutation == "revision_bool":
        source["session_revision"] = True
    if mutation == "actual_input":
        source["turn_input"]["planner_input"]["message"] += " changed"
    if mutation == "result_propose":
        value["result"] = {"decision": "propose", "draft": {}}
    with pytest.raises(ValueError):
        recovery.verified_terminal(source, value, op)


def test_current_identity_mismatch_and_closed_source_refused():
    source, value, op = fixture()
    with pytest.raises(ValueError):
        recovery.verified_terminal(source, value, Operator("bob", op.tenant, Role.ADMIN))
    source["turn_state"] = "completed"
    with pytest.raises(ValueError):
        recovery.verified_terminal(source, value, op)


def test_fresh_source_basis_detects_nested_bool_int_alias_without_planner_mutation():
    source, value, op = fixture()
    source["turn_input"]["managed_run"]["marker"] = {"value": 1}
    old = recovery.verified_terminal(source, value, op)
    original = body(old)
    source["turn_input"]["managed_run"]["marker"] = {"value": True}
    fresh = recovery.verified_terminal(source, value, op)
    assert old["source_basis_digest"] != fresh["source_basis_digest"]
    with pytest.raises(ValueError):
        recovery.validate_confirmation(original, fresh)


@pytest.mark.parametrize("confirmed", [False, 1, "true", None])
def test_explicit_confirmation_true_only_and_no_automatic_replay(confirmed):
    source, value, op = fixture()
    preview = recovery.verified_terminal(source, value, op)
    request = body(preview) | {"confirmed": confirmed}
    with pytest.raises(ValueError):
        recovery.validate_confirmation(request, preview)


def test_changed_prior_unknown_result_invalidates_original_confirmation():
    source, value, op = fixture()
    original = recovery.verified_terminal(source, value, op)
    source["turn_result_digest"] = payload_digest({"decision": "unavailable", "failure_code": "DIFFERENT"})
    fresh = recovery.verified_terminal(source, value, op)
    assert fresh["previous_result_digest"] != original["previous_result_digest"]
    with pytest.raises(ValueError):
        recovery.validate_confirmation(body(original), fresh)


def test_missing_explicit_result_field_is_not_verified_failed_receipt():
    source, value, op = fixture()
    del value["result"]
    with pytest.raises(ValueError):
        recovery.verified_terminal(source, value, op)


def test_new_pending_or_revision_changes_require_conflict_not_old_failure_overwrite():
    source, value, op = fixture()
    source["pending_action_id"] = "new-pending"
    with pytest.raises(ValueError):
        recovery.verified_terminal(source, value, op)
    source["pending_action_id"] = None
    source["session_revision"] += 1
    with pytest.raises(ValueError):
        recovery.verified_terminal(source, value, op)
