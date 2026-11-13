"""Actual signed Console callback and client V10 boundaries; no staging or native."""

from copy import deepcopy

import pytest
from fastapi import HTTPException
from test_builder_managed_tools import fixture as _base_fixture
from test_builder_rag_discovery_v3 import observed as context

from console_api import builder_managed_client as client
from console_api import builder_managed_tools as tools
from console_api import builder_rag_candidates_v3 as reader
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest


@pytest.fixture
def original(c, monkeypatch):
    return _base_fixture.__wrapped__(c, monkeypatch)


def set_version(c, original, value):
    async def change():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, original[1])
            body = deepcopy(turn.input)
            body["managed_run"]["agent_version"] = value
            body["managed_run"]["planning_policy"] = {
                'managed-builder-v1': 'builder-managed-tool-decision-v9',
                'managed-builder-v2': 'builder-managed-tool-decision-v10',
                'managed-builder-v3': 'builder-managed-tool-decision-v11',
                'managed-builder-v4': 'builder-managed-tool-decision-v12',
                'managed-builder-v5': 'builder-managed-tool-decision-v13',
                'managed-builder-v6': 'builder-managed-tool-decision-v14',
                'managed-builder-v7': 'builder-managed-tool-decision-v15',
                'managed-builder-v8': 'builder-managed-tool-decision-v16',
                'managed-builder-v9': 'builder-managed-tool-decision-v17',
                'managed-builder-v10': 'builder-managed-tool-decision-v18',
                'managed-builder-v11': 'builder-managed-tool-decision-v19',
            }[value]
            turn.input = body
            await session.commit()

    c.portal.call(change)


def catalog(original, generation):
    ctx = context(generation)
    return {
        "protocol": "builder-session-rag-candidate-profiles-v3",
        "session_id": original[0],
        "tenant_id": original[2].tenant,
        "user_id": "alice",
        "agent_id": "candidate-only",
        "version": "1",
        "document": ctx["items"][0]["profile"]["document"],
        "items": ctx["items"],
        "unavailable": [{"mode": "keyword", "code": "RAG_TEMPLATE_UNAVAILABLE"}],
        "available": True,
        "complete": False,
        "selection_is_authorization": False,
    }


@pytest.mark.parametrize("generation", ["legacy", "structured_v2", "structured_v3", "structured_14b_v4"])
def test_signed_v10_dispatch_preserves_actual_generation(c, original, monkeypatch, generation):
    set_version(c, original, "managed-builder-v10")
    called = []
    observed = catalog(original, generation)

    async def discover(sid, request, op, **kw):
        called.append(kw)
        return observed

    monkeypatch.setattr(reader, "build_candidates", discover)
    result = original[4](original[3]("discover_rag", {"query": "source.txt", "generation": generation}))
    assert result["result"]["generation"] == generation
    assert result["result"]["context"]["items"] == observed["items"]
    assert result["result_digest"] == payload_digest(result["result"])
    assert called == [{"query": "source.txt", "generation": generation}]


def test_signed_old_v9_rejects_fourth_generation_before_discovery(c, original, monkeypatch):
    set_version(c, original, "managed-builder-v9")

    async def forbidden(*args, **kwargs):
        pytest.fail("V9 must not discover structured14bV4")

    monkeypatch.setattr(reader, "build_candidates", forbidden)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag", {"query": "source.txt", "generation": "structured_14b_v4"}))
    assert exc.value.status_code == 409


def test_signed_v10_cancel_discards_late_v3_catalog(c, original, monkeypatch):
    set_version(c, original, "managed-builder-v10")

    async def discover(*args, **kwargs):
        await original[5](state="cancelled")
        return catalog(original, "structured_14b_v4")

    monkeypatch.setattr(reader, "build_candidates", discover)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag", {"query": "source.txt", "generation": "structured_14b_v4"}))
    assert exc.value.status_code == 409


@pytest.mark.parametrize("mode", ["wrong_human", "wrong_tenant", "wrong_role", "tampered", "missing"])
def test_v10_source_proof_rejected_before_catalog(c, original, monkeypatch, mode):
    set_version(c, original, "managed-builder-v10")

    async def forbidden(*args, **kwargs):
        pytest.fail("Invalid identity proof must not reach catalog")

    monkeypatch.setattr(reader, "build_candidates", forbidden)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag", {"query": "source.txt", "generation": "structured_14b_v4"}), proof_mode=mode)
    assert exc.value.status_code == 403


def terminal():
    body = {"message": "create", "history": [], "baseline": None, "capabilities": None}
    evidence = {
        "tenant_id": "tenant",
        "subject": "human:alice",
        "run_id": "run_x",
        "input_digest": payload_digest(body),
        "definition_digest": "a" * 64,
        "fresh_inference": True,
        "native_schema_sampling": True,
        "postprocessing_repair": False,
        "executes_actions": False,
        "planning_policy": "builder-managed-tool-decision-v18",
        "sampling_and_validation_bound": True,
        "sampling_adaptation_policy": "builder-jsonstring-bounded-expansion-v1",
        "tool_catalog_version": "builder-managed-tool-catalog-v6",
        "tool_catalog_digest": "c" * 64,
        "tool_catalog_bound": True,
        "execution_choice_version": "builder-observed-execution-choices-v4",
        "execution_choice_contract_digest": "d" * 64,
        "execution_choice_bound": True,
    }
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
            "agent_version": "managed-builder-v10",
            "planning_policy": evidence["planning_policy"],
        },
        "result": {
            "protocol": "builder-plan-v1",
            "decision": "clarify",
            "draft": None,
            "question": "Which document?",
            "evidence": evidence,
        },
    }
    return value, body


def check(value, body):
    return client.validate_result(
        value,
        "sid",
        "tid",
        "run_x",
        "a" * 64,
        body,
        Operator("alice", "tenant", Role.ADMIN),
        agent_version="managed-builder-v10",
        planning_policy="builder-managed-tool-decision-v18",
    )


def test_v10_client_accepts_catalog6_choice4():
    value, body = terminal()
    assert check(value, body)["decision"] == "clarify"


@pytest.mark.parametrize(
    "field,wrong",
    [
        ("tool_catalog_version", "builder-managed-tool-catalog-v4"),
        ("execution_choice_version", "builder-observed-execution-choices-v3"),
        ("tool_catalog_bound", False),
        ("execution_choice_bound", False),
        ("tool_catalog_digest", ""),
        ("execution_choice_contract_digest", ""),
        ("subject", "human:bob"),
        ("planning_policy", "builder-managed-tool-decision-v17"),
        ("raw", "private"),
    ],
)
def test_v10_client_rejects_downgrade_or_unbound_evidence(field, wrong):
    value, body = terminal()
    value["result"]["evidence"][field] = wrong
    with pytest.raises(ValueError):
        check(value, body)


@pytest.mark.parametrize("field,value", [("user_id", "bob"), ("session_id", "f" * 32), ("agent_id", "other-target")])
def test_v10_wrong_catalog_scope_is_not_adopted(c, original, monkeypatch, field, value):
    set_version(c, original, "managed-builder-v10")

    async def discover(*args, **kwargs):
        data = catalog(original, "structured_14b_v4")
        data[field] = value
        return data

    monkeypatch.setattr(reader, "build_candidates", discover)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag", {"query": "source.txt", "generation": "structured_14b_v4"}))
    assert exc.value.status_code == 502
