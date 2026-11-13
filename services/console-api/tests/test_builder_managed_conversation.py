"""Console orchestration tests; mocked HTTP is not native-model qualification."""

import json
from uuid import uuid4

import httpx
import pytest

from ai_contract.builder_managed_transport import HEADER, verify_packet
from console_api import builder_conversation as conversation
from console_api import builder_conversation_start as starts
from console_api import builder_managed_client as managed
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest


def definition(packet, tenant):
    return {
        "protocol": "managed-builder-definition-response-v1",
        "definition_digest": "a" * 64,
        "agent_id": "platform-builder-test",
        "tenant_id": tenant,
        "subject": "human:alice",
        "session_id": packet["session_id"],
        "turn_id": packet["turn_id"],
        "harness": "managed-builder",
        "version": "managed-builder-v1",
        "decision_policy": "builder-managed-tool-decision-v9",
        "model_alias": "managed-builder-planner",
    }


def setup(c, monkeypatch):
    h = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": uuid4().hex, "X-AI-User-Token": "synthetic"}
    sid = c.post("/builder/sessions", headers=h, json={"agent_id": "local-target", "version": "1"}).json()["session"]["id"]

    async def identity(*args):
        return "human:alice"

    monkeypatch.setattr(conversation.catalog, "_identity", identity)
    monkeypatch.setattr(starts, "_identity", identity)
    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME", "1")
    return h, sid


def test_managed_plan_bound_before_rpc_and_proposal_still_requires_human(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    calls = []

    def transport(request):
        packet = json.loads(request.content)
        verify_packet(request.headers[HEADER], packet, tenant=h["X-Console-Tenant"], subject="human:alice", session_id=sid)
        calls.append(packet)
        if request.url.path.endswith("managed-definition"):
            return httpx.Response(200, json=definition(json.loads(request.content), h["X-Console-Tenant"]))
        binding = packet["binding"]
        plan = binding["plan_input"]
        assert plan["capabilities"] is None
        return httpx.Response(
            200,
            json={
                "protocol": "managed-builder-run-response-v1",
                "run_id": packet["run_id"],
                "session_id": sid,
                "turn_id": binding["turn_id"],
                "state": "completed",
                "complete": True,
                "metadata": {
                    "agent_version": "managed-builder-v1",
                    "planning_policy": "builder-managed-tool-decision-v9",
                    "definition_digest": "a" * 64,
                    "tenant_id": h["X-Console-Tenant"],
                    "subject": "human:alice",
                    "input_digest": payload_digest(plan),
                },
                "result": {
                    "protocol": "builder-plan-v1",
                    "decision": "propose",
                    "question": None,
                    "draft": {"system_prompt": "Local helper", "model_alias": "default-chat", "harness": None, "config": {}},
                    "evidence": {
                        "tenant_id": h["X-Console-Tenant"],
                        "subject": "human:alice",
                        "run_id": packet["run_id"],
                        "definition_digest": "a" * 64,
                        "input_digest": payload_digest(plan),
                        "fresh_inference": True,
                        "native_schema_sampling": True,
                        "planning_policy": "builder-managed-tool-decision-v9",
                        "executes_actions": False,
                        "postprocessing_repair": False,
                    },
                },
            },
        )

    monkeypatch.setattr(managed, "_transport", httpx.MockTransport(transport))
    body = {"request_id": "managed-one", "message": "Build a local helper", "expected_revision": 0, "planning_mode": "managed-runtime-v1"}
    response = c.post(f"/builder/sessions/{sid}/conversation", headers=h, json=body)
    assert response.status_code == 200, response.text
    turn = response.json()["turn"]
    assert turn["state"] == "completed" and turn["input"]["managed_run"]["run_id"] == calls[-1]["run_id"]
    assert turn["result"]["proposal_action_id"]
    assert c.get("/agents", headers=h).json() == []
    assert c.post(f"/builder/sessions/{sid}/conversation", headers=h, json=body).json()["replayed"] is True
    assert len(calls) == 2


def test_managed_transport_timeout_keeps_unknown_and_get_does_not_redispatch(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    count = []

    def transport(request):
        count.append(request.url.path)
        if request.url.path.endswith("managed-definition"):
            return httpx.Response(200, json=definition(json.loads(request.content), h["X-Console-Tenant"]))
        raise httpx.ReadTimeout("receipt unknown")

    monkeypatch.setattr(managed, "_transport", httpx.MockTransport(transport))
    body = {"request_id": "unknown", "message": "Build a helper", "expected_revision": 0, "planning_mode": "managed-runtime-v1"}
    result = c.post(f"/builder/sessions/{sid}/conversation", headers=h, json=body).json()["turn"]
    assert result["state"] == "unknown" and result["input"]["managed_run"]
    assert c.get(f"/builder/sessions/{sid}/conversation", headers=h).status_code == 200
    assert c.post(f"/builder/sessions/{sid}/conversation", headers=h, json=body).json()["replayed"] is True
    assert len(count) == 2
    cancelled = c.post(f"/builder/sessions/{sid}/conversation/{result['id']}/cancel", headers=h)
    assert cancelled.status_code == 200 and cancelled.json()["state"] == "cancelled"
    assert cancelled.json()["inference_physically_stopped"] is False


def test_unregistered_process_is_owned_and_read_only(c, monkeypatch):
    h, sid = setup(c, monkeypatch)

    def forbidden(request):
        raise AssertionError("No Run is bound; never dispatch")

    monkeypatch.setattr(managed, "_transport", httpx.MockTransport(forbidden))
    path = f"/builder/sessions/{sid}/conversation/by-request/unsent/managed-events"
    value = c.get(path, headers=h)
    assert value.status_code == 200, value.text
    assert value.json()["phase"] == "registering" and value.json()["items"] == []
    assert c.get(path, headers={**h, "X-Console-User": "bob"}).status_code == 404
    assert c.get("/builder/conversation-starts/" + str(uuid4()) + "/managed-events", headers=h).json()["scope"]["session_id"] is None


def test_managed_start_mode_is_bound_and_cancelled_without_replanning(c, monkeypatch):
    h, _ = setup(c, monkeypatch)

    async def held(*args, **kwargs):
        raise ValueError("receipt unavailable")

    monkeypatch.setattr(managed, "plan", held)
    body = {"request_id": str(uuid4()), "message": "Build a helper", "planning_mode": "managed-runtime-v1"}
    first = c.post("/builder/conversation-starts", headers=h, json=body)
    assert first.status_code == 200, first.text
    assert first.json()["turn"]["input"]["planning_mode"] == "managed-runtime-v1"
    assert first.json()["turn"]["state"] == "unknown"
    replay = c.post("/builder/conversation-starts", headers=h, json={k: v for k, v in body.items() if k != "planning_mode"})
    assert replay.status_code == 409
    cancelled = c.post("/builder/conversation-starts/" + body["request_id"] + "/cancel", headers=h)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["turn"]["state"] == "cancelled"


def test_collect_original_completed_run_is_idempotent_and_does_not_save(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    original = {}

    async def remote(path, packet, token, op, scope, **kwargs):
        if path == "managed-definition":
            return definition(packet, op.tenant)
        if path == "managed-runs":
            original.update(packet)
            raise httpx.ReadTimeout("receipt lost")
        assert path == "managed-runs/inspect"
        binding = original["binding"]
        return {
            "run_id": original["run_id"],
            "session_id": sid,
            "turn_id": binding["turn_id"],
            "state": "completed",
            "complete": True,
            "metadata": {
                "agent_version": "managed-builder-v1",
                "planning_policy": "builder-managed-tool-decision-v9",
                "definition_digest": "a" * 64,
                "tenant_id": op.tenant,
                "subject": "human:alice",
                "input_digest": payload_digest(binding["plan_input"]),
            },
            "result": {
                "protocol": "builder-plan-v1",
                "decision": "propose",
                "question": None,
                "draft": {"system_prompt": "Original result", "model_alias": "default-chat", "harness": None, "config": {}},
                "evidence": {
                    "tenant_id": op.tenant,
                    "subject": "human:alice",
                    "run_id": original["run_id"],
                    "input_digest": payload_digest(binding["plan_input"]),
                    "definition_digest": "a" * 64,
                    "fresh_inference": True,
                    "native_schema_sampling": True,
                    "planning_policy": "builder-managed-tool-decision-v9",
                    "executes_actions": False,
                    "postprocessing_repair": False,
                },
            },
        }

    monkeypatch.setattr(managed, "rpc", remote)
    response = c.post(
        f"/builder/sessions/{sid}/conversation",
        headers=h,
        json={"request_id": "original", "message": "Build original", "expected_revision": 0, "planning_mode": "managed-runtime-v1"},
    )
    turn = response.json()["turn"]
    assert turn["state"] == "unknown"
    path = f"/builder/sessions/{sid}/conversation/{turn['id']}/collect"
    receipt = c.post(path, headers=h)
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["turn"]["state"] == "completed"
    assert c.post(path, headers=h).json()["replayed"] is True
    actions = c.get(f"/builder/sessions/{sid}", headers=h).json()["actions"]
    assert len(actions) == 1 and actions[0]["state"] == "pending"
    assert c.get("/agents", headers=h).json() == []


def test_managed_response_rejects_extra_raw_fields_and_wrong_human_metadata():
    from copy import deepcopy

    op = Operator("alice", "tenant", Role.ADMIN)
    body = {"message": "create", "history": [], "baseline": None, "capabilities": None}
    value = {
        "run_id": "run_x",
        "session_id": "sid",
        "turn_id": "tid",
        "state": "completed",
        "complete": True,
        "metadata": {
            "agent_version": "managed-builder-v1",
            "planning_policy": "builder-managed-tool-decision-v9",
            "definition_digest": "a" * 64,
            "tenant_id": "tenant",
            "subject": "human:alice",
            "input_digest": payload_digest(body),
        },
        "result": {
            "protocol": "builder-plan-v1",
            "decision": "clarify",
            "draft": None,
            "question": "Which source?",
            "evidence": {
                "tenant_id": "tenant",
                "subject": "human:alice",
                "run_id": "run_x",
                "input_digest": payload_digest(body),
                "definition_digest": "a" * 64,
                "fresh_inference": True,
                "native_schema_sampling": True,
                "planning_policy": "builder-managed-tool-decision-v9",
                "postprocessing_repair": False,
                "executes_actions": False,
            },
        },
    }
    assert (
        managed.validate_result(
            value,
            "sid",
            "tid",
            "run_x",
            "a" * 64,
            body,
            op,
            agent_version="managed-builder-v1",
            planning_policy="builder-managed-tool-decision-v9",
        )["decision"]
        == "clarify"
    )
    bad = deepcopy(value)
    bad["result"]["raw_output"] = "private provider content"
    with pytest.raises(ValueError):
        managed.validate_result(
            bad,
            "sid",
            "tid",
            "run_x",
            "a" * 64,
            body,
            op,
            agent_version="managed-builder-v1",
            planning_policy="builder-managed-tool-decision-v9",
        )
    bad = deepcopy(value)
    bad["result"]["evidence"]["headers"] = {"authorization": "private"}
    with pytest.raises(ValueError):
        managed.validate_result(
            bad,
            "sid",
            "tid",
            "run_x",
            "a" * 64,
            body,
            op,
            agent_version="managed-builder-v1",
            planning_policy="builder-managed-tool-decision-v9",
        )
    bad = deepcopy(value)
    bad["metadata"]["subject"] = "human:bob"
    with pytest.raises(ValueError):
        managed.validate_result(
            bad,
            "sid",
            "tid",
            "run_x",
            "a" * 64,
            body,
            op,
            agent_version="managed-builder-v1",
            planning_policy="builder-managed-tool-decision-v9",
        )


@pytest.mark.parametrize(
    ("version", "policy"),
    [
        ("managed-builder-v2", "builder-managed-tool-decision-v10"),
        ("managed-builder-v3", "builder-managed-tool-decision-v11"),
        ("managed-builder-v4", "builder-managed-tool-decision-v12"),
        ("managed-builder-v5", "builder-managed-tool-decision-v13"),
        ("managed-builder-v6", "builder-managed-tool-decision-v14"),
    ],
)
def test_versioned_result_cannot_downgrade_its_bound_profile(version, policy):
    from copy import deepcopy

    op = Operator("alice", "tenant", Role.ADMIN)
    body = {"message": "create", "history": [], "baseline": None, "capabilities": None}
    value = {
        "run_id": "run_x",
        "session_id": "sid",
        "turn_id": "tid",
        "state": "completed",
        "complete": True,
        "metadata": {
            "definition_digest": "a" * 64,
            "tenant_id": "tenant",
            "subject": "human:alice",
            "input_digest": payload_digest(body),
            "agent_version": version,
            "planning_policy": policy,
        },
        "result": {
            "protocol": "builder-plan-v1",
            "decision": "clarify",
            "draft": None,
            "question": "Which source?",
            "evidence": {
                "tenant_id": "tenant",
                "subject": "human:alice",
                "run_id": "run_x",
                "input_digest": payload_digest(body),
                "definition_digest": "a" * 64,
                "fresh_inference": True,
                "postprocessing_repair": False,
                "executes_actions": False,
                "native_schema_sampling": True,
                "planning_policy": policy,
                "sampling_and_validation_bound": True,
                "sampling_adaptation_policy": "builder-jsonstring-bounded-expansion-v1",
            },
        },
    }

    if version in {"managed-builder-v4", "managed-builder-v5", "managed-builder-v6"}:
        value["result"]["evidence"].update(
            tool_catalog_version="builder-managed-tool-catalog-v1", tool_catalog_digest="c" * 64, tool_catalog_bound=True
        )

    if version == "managed-builder-v6":
        value["result"]["evidence"].update(
            tool_catalog_version="builder-managed-tool-catalog-v2",
            execution_choice_version="builder-observed-execution-choices-v1",
            execution_choice_contract_digest="d" * 64,
            execution_choice_bound=True,
        )

    def check(candidate):
        return managed.validate_result(
            candidate,
            "sid",
            "tid",
            "run_x",
            "a" * 64,
            body,
            op,
            agent_version=version,
            planning_policy=policy,
        )

    assert check(value)["decision"] == "clarify"
    for candidate_policy in (None, "unknown", "builder-managed-tool-decision-v9"):
        bad = deepcopy(value)
        bad["result"]["evidence"]["planning_policy"] = candidate_policy
        with pytest.raises(ValueError):
            check(bad)
    for key, changed in (
        ("sampling_and_validation_bound", False),
        ("sampling_adaptation_policy", "unknown"),
        ("native_schema_sampling", False),
    ):
        bad = deepcopy(value)
        bad["result"]["evidence"][key] = changed
        with pytest.raises(ValueError):
            check(bad)
    for key, changed in (("agent_version", "managed-builder-v1"), ("planning_policy", "builder-managed-tool-decision-v9")):
        bad = deepcopy(value)
        bad["metadata"][key] = changed
        with pytest.raises(ValueError):
            check(bad)
    if version in {"managed-builder-v4", "managed-builder-v5", "managed-builder-v6"}:
        for key, changed in (("tool_catalog_version", "unknown"), ("tool_catalog_digest", ""), ("tool_catalog_bound", False)):
            bad = deepcopy(value)
            bad["result"]["evidence"][key] = changed
            with pytest.raises(ValueError):
                check(bad)
    if version == "managed-builder-v6":
        for key, wrong in (
            ("execution_choice_version", "unknown"),
            ("execution_choice_contract_digest", ""),
            ("execution_choice_bound", False),
            ("tool_catalog_version", "builder-managed-tool-catalog-v1"),
        ):
            bad = deepcopy(value)
            bad["result"]["evidence"][key] = wrong
            with pytest.raises(ValueError):
                check(bad)
    assert managed.bound_profile({}) == ("managed-builder-v1", "builder-managed-tool-decision-v9")
    with pytest.raises(ValueError):
        managed.bound_profile({"agent_version": version})


@pytest.mark.parametrize("policy", [None, "unknown", "builder-managed-tool-decision-v9"])
def test_v2_descriptor_rejects_unbound_policy_before_run_admission(c, monkeypatch, policy):
    h, sid = setup(c, monkeypatch)
    calls = []

    def transport(request):
        calls.append(request.url.path)
        assert request.url.path.endswith("managed-definition")
        value = definition(json.loads(request.content), h["X-Console-Tenant"])
        value.update(version="managed-builder-v2", decision_policy=policy)
        return httpx.Response(200, json=value)

    monkeypatch.setattr(managed, "_transport", httpx.MockTransport(transport))
    response = c.post(
        f"/builder/sessions/{sid}/conversation",
        headers=h,
        json={
            "request_id": "mismatched-descriptor",
            "message": "Build a local helper",
            "expected_revision": 0,
            "planning_mode": "managed-runtime-v1",
        },
    )
    assert response.status_code == 200
    turn = response.json()["turn"]
    assert turn["state"] == "unknown"
    assert not turn["input"].get("managed_run")
    assert len(calls) == 1
    assert c.get(f"/builder/sessions/{sid}", headers=h).json()["actions"] == []


def test_historical_profile_fallback_requires_both_keys_absent():
    assert managed.bound_profile({}) == ("managed-builder-v1", "builder-managed-tool-decision-v9")
    for binding in (
        {"agent_version": None, "planning_policy": None},
        {"agent_version": None},
        {"planning_policy": None},
        {"agent_version": "managed-builder-v2", "planning_policy": "builder-managed-tool-decision-v9"},
    ):
        with pytest.raises(ValueError):
            managed.bound_profile(binding)
