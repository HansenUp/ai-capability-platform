from copy import deepcopy

import pytest

from runtime.execution.builder_confirmation_result_v1 import BINDINGS, consume, digest


def example():
    value = {"protocol": "builder-confirmation-observation-v1", "tenant_id": "test", "user_id": "alice",
        "session_id": "s", "turn_id": "t", "parent_run_id": "run_" + "a" * 20, "action_id": "action",
        "payload_digest": "b" * 64, "candidate_digest": "c" * 64, "agent_id": "target", "version": "1",
        "state": "completed", "saved_revision": 1, "authorizes_actions": False, "executes_actions": False,
        "requires_resource_reauthorization": True}
    value["observation_digest"] = digest(value)
    return value, {k: value[k] for k in BINDINGS}


def test_explicit_new_run_consumes_result_without_resume_or_permission():
    value, expected = example()
    original = deepcopy(value)
    result = consume(value, expected=expected, new_run_id="run_" + "d" * 20, origin_verified=True)
    assert result["same_run_resume"] is False and result["authorizes_actions"] is False
    assert value == original


@pytest.mark.parametrize("change", ["tenant_id", "user_id", "session_id", "turn_id", "parent_run_id", "action_id",
    "payload_digest", "candidate_digest", "agent_id", "version", "state", "saved_revision", "authorizes_actions",
    "executes_actions", "requires_resource_reauthorization", "observation_digest", "origin", "same_run", "extra"])
def test_reject_changed_binding_even_with_recomputed_self_hash(change):
    value, expected = example()
    new_id, origin = "run_" + "d" * 20, True
    if change == "origin":
        origin = False
    elif change == "same_run":
        new_id = expected["parent_run_id"]
    elif change == "extra":
        value["confirm"] = True
    else:
        value[change] = {"state": "pending", "saved_revision": True, "authorizes_actions": True,
            "executes_actions": True, "requires_resource_reauthorization": False}.get(change, "changed")
    if change != "observation_digest":
        value["observation_digest"] = digest({k: v for k, v in value.items() if k != "observation_digest"})
    with pytest.raises(ValueError):
        consume(value, expected=expected, new_run_id=new_id, origin_verified=origin)


def signed_example(monkeypatch):
    from ai_contract.builder_managed_transport import sign_packet
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "00" * 32)
    value, expected = example()
    expected["session_id"] = "1" * 32
    value["session_id"] = expected["session_id"]
    value["observation_digest"] = digest({k: v for k, v in value.items() if k != "observation_digest"})
    child = "run_" + "d" * 20
    body = {"child_run_id": child, **{k: expected[k] for k in (
        "parent_run_id", "action_id", "payload_digest", "candidate_digest", "agent_id", "version")}}
    response = {"protocol": "builder-confirmation-bridge-response-v1", "purpose": "confirmation-observation",
        "direction": "response", "session_id": expected["session_id"], "turn_id": expected["turn_id"],
        "operator_role": "ADMIN", "binding": body, "observation": value}
    proof = sign_packet(response, tenant="test", subject="human:alice", session_id=expected["session_id"])
    return response, proof, expected, child


def test_actual_signed_response_consumed_only_after_transport_verification(monkeypatch):
    from runtime.execution.builder_confirmation_result_v1 import consume_signed_response
    response, proof, expected, child = signed_example(monkeypatch)
    result = consume_signed_response(response, proof=proof, expected=expected, current_run_id=child, operator_role="ADMIN")
    assert result["run_id"] == child and result["same_run_resume"] is False


@pytest.mark.parametrize("change", ["proof", "direction", "purpose", "child", "parent", "action",
                                    "observation", "origin_verified", "operator_role"])
def test_signed_consumer_rejects_changed_response_or_binding(monkeypatch, change):
    from runtime.execution.builder_confirmation_result_v1 import consume_signed_response
    response, proof, expected, child = signed_example(monkeypatch)
    if change == "proof":
        proof = "invalid"
    elif change == "child":
        child = "run_" + "e" * 20
    elif change == "parent":
        expected["parent_run_id"] = "run_" + "e" * 20
    elif change == "action":
        expected["action_id"] = "different"
    elif change == "observation":
        response["observation"]["saved_revision"] = 2
        response["observation"]["observation_digest"] = digest({
            k: v for k, v in response["observation"].items() if k != "observation_digest"})
    else:
        response[change] = True if change == "origin_verified" else "other"
    with pytest.raises(ValueError):
        consume_signed_response(response, proof=proof, expected=expected, current_run_id=child, operator_role="ADMIN")
