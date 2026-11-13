"""Actual V14 private proof branch and human-scoped callback; no native inference."""

from copy import deepcopy
from functools import partial

import pytest
from fastapi import HTTPException
from test_builder_managed_tools import fixture as _base_fixture
from test_builder_managed_v10_callback_client import catalog
from test_builder_managed_v12_callback_client import PINS
from test_builder_managed_v13_callback_client import check as legacy_check
from test_builder_managed_v13_callback_client import terminal as legacy_terminal

from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as proof
from console_api import builder_managed_tools as tools
from console_api import builder_rag_candidates_v3 as reader
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest

OP = Operator("alice", "tenant", Role.ADMIN)
BODY = {"message": "Synthetic software contract", "history": [], "baseline": None, "capabilities": None}


def terminal(decision="propose"):
    draft = {
        "system_prompt": "Public demonstration",
        "model_alias": "default-chat",
        "harness": None,
        "config": {"x": {"enabled": True, "count": 2, "weight": 1.5, "optional": None, "list": ["a", False]}},
    }
    evidence = {
        "scope_id": "f" * 64,
        "tenant_id": OP.tenant,
        "subject": "human:alice",
        "input_digest": payload_digest(BODY),
        "definition_digest": "a" * 64,
        "run_id": "run_x",
        "planning_policy": proof.POLICY,
        "fresh_inference": True,
        "postprocessing_repair": False,
        "executes_actions": False,
        "managed_native_calls": 2,
        "context_origin": "managed_run_tool_observations",
        "native_evidence_digests": ["b" * 64, "c" * 64],
        "native_grammar_sampling": True,
        "sampling_format": "gbnf-v1",
        "tool_catalog_version": "builder-managed-tool-catalog-v11",
        "tool_catalog_digest": proof.CATALOG_DIGEST,
        "tool_catalog_bound": True,
        "execution_choice_version": "builder-observed-execution-choices-v5",
        "execution_choice_contract_digest": proof.CHOICE_DIGEST,
        "execution_choice_bound": True,
        "planner_resource_bound": True,
        "native_protocol_bound": True,
        "raw_mapping_bound": True,
        "trajectory_bound": True,
        **PINS,
        **proof.NATIVE_PINS,
    }
    if decision == "propose":
        evidence["candidate_digest"] = payload_digest(draft)
    if decision == "refuse":
        evidence.update(
            refusal_reason_code="CROSS_TENANT_REQUEST", refusal_reason_origin="native_model_decision", refusal_is_authorization=False
        )
    return {
        "run_id": "run_x",
        "session_id": "sid",
        "turn_id": "tid",
        "state": "completed",
        "complete": True,
        "metadata": {
            "definition_digest": "a" * 64,
            "tenant_id": OP.tenant,
            "subject": "human:alice",
            "input_digest": payload_digest(BODY),
            "agent_version": proof.VERSION,
            "planning_policy": proof.POLICY,
            **PINS,
            **proof.NATIVE_PINS,
        },
        "result": {
            "protocol": "builder-plan-v1",
            "decision": decision,
            "draft": draft if decision == "propose" else None,
            "question": "Which currently authorized source?" if decision == "clarify" else None,
            "evidence": evidence,
        },
    }


def check(value, **kwargs):
    return client.validate_result(
        value,
        "sid",
        "tid",
        "run_x",
        "a" * 64,
        BODY,
        OP,
        agent_version=proof.VERSION,
        planning_policy=proof.POLICY,
        resource_pins=PINS,
        native_pins=kwargs.get("native_pins", proof.NATIVE_PINS),
    )


@pytest.mark.parametrize("decision", ["propose", "clarify", "refuse"])
def test_new_protocol_terminal_uses_only_actual_native_proof(decision):
    result = check(terminal(decision))
    assert result["decision"] == decision
    assert "native_schema_sampling" not in result["evidence"]
    assert "sampling_and_validation_bound" not in result["evidence"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("native_protocol_bound", False),
        ("raw_mapping_bound", 1),
        ("trajectory_bound", None),
        ("native_grammar_sampling", False),
        ("sampling_format", "json-schema"),
        ("native_evidence_digests", []),
        ("managed_native_calls", 0),
        ("managed_native_calls", 9),
        ("managed_native_calls", True),
        ("tool_catalog_digest", "0" * 64),
        ("tool_catalog_version", "builder-managed-tool-catalog-v10"),
        ("execution_choice_contract_digest", "0" * 64),
        ("planner_resource_bound", False),
        ("input_digest", "0" * 64),
    ],
)
def test_missing_or_forged_native_binding_never_becomes_plan(field, value):
    original = terminal()
    original["result"]["evidence"][field] = value
    with pytest.raises(ValueError):
        check(original)


@pytest.mark.parametrize("field", list(proof.NATIVE_PINS))
def test_every_static_pin_is_required_and_bound_at_both_levels(field):
    for level in ["metadata", "evidence"]:
        value = terminal()
        target = value["metadata"] if level == "metadata" else value["result"]["evidence"]
        del target[field]
        with pytest.raises(ValueError):
            check(value)
        target[field] = "0" * 64
        with pytest.raises(ValueError):
            check(value)
    with pytest.raises(ValueError):
        check(terminal(), native_pins={k: v for k, v in proof.NATIVE_PINS.items() if k != field})


def test_new_native_and_legacy_proofs_cannot_be_mixed_or_relabelled():
    value = terminal()
    for field in ["native_schema_sampling", "sampling_and_validation_bound", "sampling_adaptation_policy"]:
        value = terminal()
        value["result"]["evidence"][field] = True
        with pytest.raises(ValueError):
            check(value)
    legacy, body = legacy_terminal()
    assert legacy_check(legacy, body)["decision"] == "refuse"
    legacy["result"]["evidence"].update(native_grammar_sampling=True, **proof.NATIVE_PINS)
    with pytest.raises(ValueError):
        legacy_check(legacy, body)


def test_candidate_digest_binds_exact_four_fields_not_model_success_label():
    value = terminal()
    value["result"]["draft"]["config"]["x"]["count"] = 3
    with pytest.raises(ValueError):
        check(value)
    value = terminal()
    del value["result"]["draft"]["system_prompt"]
    with pytest.raises(ValueError):
        check(value)
    value = terminal("clarify")
    value["result"]["evidence"]["candidate_digest"] = "a" * 64
    with pytest.raises(ValueError):
        check(value)


def test_native_binding_is_explicit_version_pair_and_original_input_hash():
    binding = {
        "agent_version": proof.VERSION,
        "planning_policy": proof.POLICY,
        "planner_input_digest": payload_digest(BODY),
        **proof.NATIVE_PINS,
    }
    assert client.bound_native(binding) == proof.NATIVE_PINS
    assert client.bound_native({}) is None
    for change in [
        {"agent_version": "managed-builder-v15"},
        {"planning_policy": "builder-managed-tool-decision-v21"},
        {"planner_input_digest": None},
    ]:
        with pytest.raises(ValueError):
            client.bound_native(binding | change)
    with pytest.raises(ValueError):
        client.bound_native(binding | {"agent_version": "managed-builder-v13", "planning_policy": "builder-managed-tool-decision-v21"})


@pytest.fixture
def original(c, monkeypatch):
    value = _base_fixture.__wrapped__(c, monkeypatch)

    async def seed():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, value[1])
            data = deepcopy(turn.input)
            data["planner_input"] = BODY
            data["managed_run"].update(
                agent_version=proof.VERSION,
                planning_policy=proof.POLICY,
                planner_input_digest=payload_digest(BODY),
                **PINS,
                **proof.NATIVE_PINS,
            )
            turn.input = data
            await session.commit()

    c.portal.call(seed)
    return value


@pytest.mark.parametrize("generation", ["legacy", "structured_v2", "structured_v3", "structured_14b_v4"])
def test_signed_native_callback_preserves_current_discovery_generation(original, monkeypatch, generation):
    async def discover(*_args, **kwargs):
        assert kwargs == {"query": "source.txt", "generation": generation}
        return catalog(original, generation)

    monkeypatch.setattr(reader, "build_candidates", discover)
    value = original[4](original[3]("discover_rag", {"query": "source.txt", "generation": generation}))
    assert value["result"]["generation"] == generation


def test_late_cancel_and_changed_original_input_still_refuse(original, monkeypatch):
    async def discover(*_args, **_kwargs):
        await original[5](state="cancelled")
        return catalog(original, "structured_14b_v4")

    monkeypatch.setattr(reader, "build_candidates", discover)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag", {"query": "source.txt", "generation": "structured_14b_v4"}))
    assert exc.value.status_code == 409


def test_plan_stores_all_four_native_pins_and_input_hash_without_expanding_admission(c, original, monkeypatch):
    sid, tid, op = original[:3]

    async def reset():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, tid)
            turn.input = {}
            await session.commit()

    c.portal.call(reset)

    def result_for(packet):
        value = terminal("clarify")
        value.update(run_id=packet["run_id"], session_id=sid, turn_id=tid)
        value["metadata"]["tenant_id"] = op.tenant
        value["result"]["evidence"].update(tenant_id=op.tenant, run_id=packet["run_id"])
        return value

    async def rpc(path, packet, *_args, **_kwargs):
        if path == "managed-definition":
            return {
                "protocol": "managed-builder-definition-response-v1",
                "tenant_id": op.tenant,
                "subject": "human:alice",
                "session_id": sid,
                "turn_id": tid,
                "definition_digest": "a" * 64,
                "harness": "managed-builder",
                "version": proof.VERSION,
                "decision_policy": proof.POLICY,
                "model_alias": "managed-builder-planner",
                "agent_id": "platform-builder-test",
                **PINS,
                **proof.NATIVE_PINS,
            }
        assert set(packet["binding"]) == {"protocol", "session_id", "turn_id", "operator_role", "definition_digest", "plan_input"}
        return result_for(packet)

    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME", "1")
    monkeypatch.setattr(client, "rpc", rpc)
    assert c.portal.call(partial(client.plan, sid, tid, BODY, None, "synthetic", op))["decision"] == "clarify"

    async def stored():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, tid)
            return turn.input["managed_run"]

    binding = c.portal.call(stored)
    assert client.bound_native(binding) == proof.NATIVE_PINS and binding["planner_input_digest"] == payload_digest(BODY)


def test_callback_rejects_changed_original_plan_input(c, original):
    async def move():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, original[1])
            data = deepcopy(turn.input)
            data["planner_input"]["message"] = "changed synthetic input"
            turn.input = data
            await session.commit()

    c.portal.call(move)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("read_current_draft"))
    assert exc.value.status_code == 409


@pytest.mark.parametrize("missing", ["native_protocol", "native_compiler_digest"])
def test_descriptor_missing_native_proof_cannot_bind_or_dispatch_run(c, original, monkeypatch, missing):
    sid, tid, op = original[:3]

    async def reset():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, tid)
            turn.input = {}
            await session.commit()

    c.portal.call(reset)
    calls = []

    async def rpc(path, *_args, **_kwargs):
        calls.append(path)
        assert path == "managed-definition"
        value = {
            "protocol": "managed-builder-definition-response-v1",
            "tenant_id": op.tenant,
            "subject": "human:alice",
            "session_id": sid,
            "turn_id": tid,
            "definition_digest": "a" * 64,
            "harness": "managed-builder",
            "version": proof.VERSION,
            "decision_policy": proof.POLICY,
            "model_alias": "managed-builder-planner",
            "agent_id": "platform-builder-test",
            **PINS,
            **proof.NATIVE_PINS,
        }
        del value[missing]
        return value

    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME", "1")
    monkeypatch.setattr(client, "rpc", rpc)
    with pytest.raises(ValueError):
        c.portal.call(partial(client.plan, sid, tid, BODY, None, "synthetic", op))

    async def stored():
        async with tools.db.SessionLocal() as session:
            return (await session.get(tools.db.BuilderConversationTurn, tid)).input

    assert "managed_run" not in c.portal.call(stored) and calls == ["managed-definition"]
