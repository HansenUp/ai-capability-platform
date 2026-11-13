"""V12 resource proof is tied to the original private definition and Run."""
from copy import deepcopy
from functools import partial

import pytest
from fastapi import HTTPException
from test_builder_managed_tools import fixture as _base_fixture
from test_builder_managed_v10_callback_client import catalog
from test_builder_managed_v11_callback_client import v11_terminal

from console_api import builder_managed_client as client
from console_api import builder_managed_tools as tools
from console_api import builder_rag_candidates_v3 as reader
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest

PINS = {"planner_manifest_digest": "bb1403251f973ae203327befe5d940d8d8ec296d1a7040aa10935f2ffcdcb25e",
        "planner_resource_contract_digest": "1b26c06ed9794b48b721f136c1a461fa5a61430138cf20349729770f5757c5d4"}


@pytest.fixture
def original(c, monkeypatch):
    value = _base_fixture.__wrapped__(c, monkeypatch)
    async def change():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, value[1])
            body = deepcopy(turn.input)
            body["managed_run"].update(agent_version="managed-builder-v12", planning_policy="builder-managed-tool-decision-v20", **PINS)
            turn.input = body
            await session.commit()
    c.portal.call(change)
    return value


def terminal():
    value, body = v11_terminal()
    value["metadata"].update(agent_version="managed-builder-v12", planning_policy="builder-managed-tool-decision-v20", **PINS)
    value["result"]["evidence"].update(planning_policy="builder-managed-tool-decision-v20",
        tool_catalog_version="builder-managed-tool-catalog-v8", planner_resource_bound=True, **PINS)
    return value, body


def check(value, body, pins=PINS):
    return client.validate_result(value, "sid", "tid", "run_x", "a"*64, body,
        Operator("alice", "tenant", Role.ADMIN), agent_version="managed-builder-v12",
        planning_policy="builder-managed-tool-decision-v20", resource_pins=pins)


def test_v12_accepts_only_matching_original_resource_pins():
    value, body = terminal()
    assert check(value, body)["decision"] == "clarify"
    assert client.bound_resource({
        "agent_version": "managed-builder-v12", "planning_policy": "builder-managed-tool-decision-v20", **PINS,
    }) == PINS
    assert client.bound_resource({"agent_version": "managed-builder-v11", "planning_policy": "builder-managed-tool-decision-v19"}) is None
    assert client.bound_resource({}) is None


@pytest.mark.parametrize("pins", [None, {}, {**PINS, "extra": "d"*64}, {**PINS, "planner_manifest_digest": None},
    {**PINS, "planner_resource_contract_digest": "invalid"}])
def test_v12_missing_or_malformed_expected_resources_rejected(pins):
    value, body = terminal()
    with pytest.raises(ValueError):
        check(value, body, pins)


@pytest.mark.parametrize("where,field,wrong", [
    ("metadata", "planner_manifest_digest", "d"*64),
    ("metadata", "planner_resource_contract_digest", "d"*64),
    ("evidence", "planner_manifest_digest", "d"*64),
    ("evidence", "planner_resource_contract_digest", "d"*64),
    ("evidence", "planner_resource_bound", False),
    ("evidence", "planner_resource_bound", 1),
    ("evidence", "raw", "private"),
    ("evidence", "tool_catalog_version", "builder-managed-tool-catalog-v7"),
    ("evidence", "execution_choice_version", "builder-observed-execution-choices-v4"),
])
def test_v12_resource_mismatch_and_unbound_or_raw_rejected(where, field, wrong):
    value, body = terminal()
    target = value["metadata"] if where == "metadata" else value["result"]["evidence"]
    target[field] = wrong
    with pytest.raises(ValueError):
        check(value, body)


@pytest.mark.parametrize("where", ["metadata", "evidence"])
def test_v12_omitted_resource_field_rejected(where):
    value, body = terminal()
    target = value["metadata"] if where == "metadata" else value["result"]["evidence"]
    del target["planner_manifest_digest"]
    with pytest.raises(ValueError):
        check(value, body)


def test_v12_failed_receipt_still_needs_exact_resource_metadata():
    value, body = terminal()
    value.update(state="failed", result=None)
    with pytest.raises(client.ManagedTerminalFailure):
        check(value, body)
    value["metadata"]["planner_manifest_digest"] = "d"*64
    with pytest.raises(ValueError) as exc:
        check(value, body)
    assert type(exc.value) is ValueError


def test_v11_does_not_silently_accept_new_resource_evidence():
    value, body = v11_terminal()
    kwargs = {"agent_version": "managed-builder-v11", "planning_policy": "builder-managed-tool-decision-v19"}
    assert client.validate_result(value, "sid", "tid", "run_x", "a"*64, body, Operator("alice", "tenant", Role.ADMIN), **kwargs)
    value["result"]["evidence"].update(PINS)
    with pytest.raises(ValueError):
        client.validate_result(value, "sid", "tid", "run_x", "a"*64, body, Operator("alice", "tenant", Role.ADMIN), **kwargs)


@pytest.mark.parametrize("generation", ["legacy", "structured_v2", "structured_v3", "structured_14b_v4"])
def test_v12_signed_callback_retains_explicit_generation(original, monkeypatch, generation):
    expected = catalog(original, generation)
    async def discover(*args, **kwargs):
        assert kwargs == {"query": "source.txt", "generation": generation}
        return expected
    monkeypatch.setattr(reader, "build_candidates", discover)
    result = original[4](original[3]("discover_rag", {"query": "source.txt", "generation": generation}))
    assert result["result"]["generation"] == generation
    assert result["result_digest"] == payload_digest(result["result"])


@pytest.mark.parametrize("field,wrong", [("planner_manifest_digest", None), ("planner_resource_contract_digest", "bad")])
def test_v12_stored_resource_binding_denies_even_read(c, original, field, wrong):
    async def corrupt():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, original[1])
            body = deepcopy(turn.input)
            body["managed_run"][field] = wrong
            turn.input = body
            await session.commit()
    c.portal.call(corrupt)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("read_current_draft", {}))
    assert exc.value.status_code == 409


def test_v12_late_cancel_discards_resource_bound_catalog(original, monkeypatch):
    async def discover(*args, **kwargs):
        await original[5](state="cancelled")
        return catalog(original, "structured_14b_v4")
    monkeypatch.setattr(reader, "build_candidates", discover)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag", {"query": "source.txt", "generation": "structured_14b_v4"}))
    assert exc.value.status_code == 409


def test_plan_persists_original_descriptor_pins_without_expanding_admission(c, original, monkeypatch):
    sid, tid, op = original[:3]
    async def clear_binding():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, tid)
            turn.input = {}
            await session.commit()
    c.portal.call(clear_binding)
    calls = []
    value, body = terminal()
    async def rpc(path, packet, token, who, session_id, **kwargs):
        calls.append((path, packet))
        if path == "managed-definition":
            return {"protocol": "managed-builder-definition-response-v1", "tenant_id": op.tenant,
                "subject": "human:"+op.user, "session_id": sid, "turn_id": tid, "definition_digest": "a"*64,
                "harness": "managed-builder", "version": "managed-builder-v12", "decision_policy": "builder-managed-tool-decision-v20",
                "model_alias": "managed-builder-planner", "agent_id": "platform-builder-test", **PINS}
        assert path == "managed-runs"
        assert set(packet["binding"]) == {"protocol", "session_id", "turn_id", "operator_role", "definition_digest", "plan_input"}
        result = deepcopy(value)
        result.update(run_id=packet["run_id"], session_id=sid, turn_id=tid)
        result["metadata"].update(tenant_id=op.tenant)
        result["result"]["evidence"].update(tenant_id=op.tenant, run_id=packet["run_id"])
        return result
    monkeypatch.setattr(client, "rpc", rpc)
    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME", "1")
    assert c.portal.call(partial(client.plan, sid, tid, body, None, "synthetic", op))["decision"] == "clarify"
    async def read():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, tid)
            return turn.input["managed_run"]
    stored = c.portal.call(read)
    assert client.bound_resource(stored) == PINS
    assert [path for path, _ in calls] == ["managed-definition", "managed-runs"]


@pytest.mark.parametrize("field,wrong", [("planner_manifest_digest", None), ("planner_resource_contract_digest", "bad")])
def test_bad_definition_resource_proof_never_registers_or_admits(c, original, monkeypatch, field, wrong):
    sid, tid, op = original[:3]
    async def clear_binding():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, tid)
            turn.input = {}
            await session.commit()
    c.portal.call(clear_binding)
    calls = []
    async def rpc(path, packet, *args, **kwargs):
        calls.append(path)
        assert path == "managed-definition", "invalid descriptor must never admit a Run"
        return {"protocol": "managed-builder-definition-response-v1", "tenant_id": op.tenant,
            "subject": "human:"+op.user, "session_id": sid, "turn_id": tid, "definition_digest": "a"*64,
            "harness": "managed-builder", "version": "managed-builder-v12", "decision_policy": "builder-managed-tool-decision-v20",
            "model_alias": "managed-builder-planner", "agent_id": "platform-builder-test", **PINS, field: wrong}
    monkeypatch.setattr(client, "rpc", rpc)
    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME", "1")
    _, body = terminal()
    with pytest.raises(ValueError):
        c.portal.call(partial(client.plan, sid, tid, body, None, "synthetic", op))
    assert calls == ["managed-definition"]
    async def read():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, tid)
            return turn.input
    assert "managed_run" not in c.portal.call(read)
