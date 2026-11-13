"""V11/V19 actual Console transport boundaries; no model or case labels."""
from copy import deepcopy
from functools import partial

import pytest
from fastapi import HTTPException
from test_builder_managed_tools import fixture as _base_fixture
from test_builder_managed_v10_callback_client import catalog, set_version, terminal

from console_api import builder_managed_client as client
from console_api import builder_managed_tools as tools
from console_api import builder_rag_candidates_v3 as reader
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest


@pytest.fixture
def original(c, monkeypatch):
    value = _base_fixture.__wrapped__(c, monkeypatch)
    set_version(c, value, "managed-builder-v11")
    return value


@pytest.mark.parametrize("generation", ["legacy", "structured_v2", "structured_v3", "structured_14b_v4"])
def test_v11_signed_callback_uses_current_four_state_reader(original, monkeypatch, generation):
    expected = catalog(original, generation)
    calls = []
    async def discover(sid, request, op, **kwargs):
        calls.append((sid, op.user, op.tenant, kwargs))
        assert not request.query_params
        return expected
    monkeypatch.setattr(reader, "build_candidates", discover)
    result = original[4](original[3]("discover_rag", {"query": "source.txt", "generation": generation}))
    assert result["result"]["generation"] == generation
    assert result["result"]["context"]["items"] == expected["items"]
    assert result["result_digest"] == payload_digest(result["result"])
    assert calls == [(original[0], "alice", original[2].tenant, {"query": "source.txt", "generation": generation})]


@pytest.mark.parametrize("mode", ["wrong_human", "wrong_tenant", "wrong_role", "tampered", "missing"])
def test_v11_bad_origin_never_reaches_reader(original, monkeypatch, mode):
    async def forbidden(*args, **kwargs):
        pytest.fail("Invalid proof cannot read catalog")
    monkeypatch.setattr(reader, "build_candidates", forbidden)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag", {"query": "source.txt", "generation": "structured_14b_v4"}), proof_mode=mode)
    assert exc.value.status_code == 403


def test_v11_late_cancel_discards_catalog(original, monkeypatch):
    async def discover(*args, **kwargs):
        await original[5](state="cancelled")
        return catalog(original, "structured_14b_v4")
    monkeypatch.setattr(reader, "build_candidates", discover)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag", {"query": "source.txt", "generation": "structured_14b_v4"}))
    assert exc.value.status_code == 409


@pytest.mark.parametrize("field,value", [("user_id", "bob"), ("session_id", "f"*32), ("agent_id", "wrong")])
def test_v11_foreign_catalog_never_adopted(original, monkeypatch, field, value):
    async def discover(*args, **kwargs):
        result = catalog(original, "structured_14b_v4")
        result[field] = value
        return result
    monkeypatch.setattr(reader, "build_candidates", discover)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag", {"query": "source.txt", "generation": "structured_14b_v4"}))
    assert exc.value.status_code == 502


def v11_terminal():
    value, body = terminal()
    value = deepcopy(value)
    value["metadata"].update(agent_version="managed-builder-v11", planning_policy="builder-managed-tool-decision-v19")
    value["result"]["evidence"].update(planning_policy="builder-managed-tool-decision-v19",
        tool_catalog_version="builder-managed-tool-catalog-v7", execution_choice_version="builder-observed-execution-choices-v5")
    return value, body


def check(value, body, *, version="managed-builder-v11", policy="builder-managed-tool-decision-v19"):
    return client.validate_result(value, "sid", "tid", "run_x", "a"*64, body,
        Operator("alice", "tenant", Role.ADMIN), agent_version=version, planning_policy=policy)


def test_new_profile_explicit_pair_and_legacy_history_unchanged():
    assert client.bound_profile({"agent_version": "managed-builder-v11", "planning_policy": "builder-managed-tool-decision-v19"}) == (
        "managed-builder-v11", "builder-managed-tool-decision-v19")
    assert client.bound_profile({}) == ("managed-builder-v1", "builder-managed-tool-decision-v9")
    value, body = terminal()
    assert check(value, body, version="managed-builder-v10", policy="builder-managed-tool-decision-v18")["decision"] == "clarify"
    value, body = v11_terminal()
    assert check(value, body)["decision"] == "clarify"


@pytest.mark.parametrize("field,wrong", [
    ("tool_catalog_version", "builder-managed-tool-catalog-v6"),
    ("execution_choice_version", "builder-observed-execution-choices-v4"),
    ("tool_catalog_bound", False), ("execution_choice_bound", False),
    ("sampling_and_validation_bound", False), ("sampling_adaptation_policy", "unknown"),
    ("tool_catalog_digest", ""), ("execution_choice_contract_digest", ""),
    ("subject", "human:bob"), ("planning_policy", "builder-managed-tool-decision-v18"),
    ("executes_actions", True), ("raw", "private"),
])
def test_v11_client_rejects_downgrade_unbound_scope_or_extra(field, wrong):
    value, body = v11_terminal()
    value["result"]["evidence"][field] = wrong
    with pytest.raises(ValueError):
        check(value, body)


@pytest.mark.parametrize("version,policy", [
    ("managed-builder-v11", "builder-managed-tool-decision-v18"),
    ("managed-builder-v10", "builder-managed-tool-decision-v19"),
    ("managed-builder-v999", "builder-managed-tool-decision-v999"),
])
def test_profile_mismatch_and_future_versions_fail_closed(version, policy):
    with pytest.raises(ValueError):
        client.bound_profile({"agent_version": version, "planning_policy": policy})


def test_v11_requires_explicit_generation_and_rejects_unknown_generation():
    for args in [{"query": "source.txt"}, {"query": "source.txt", "generation": "future"}]:
        with pytest.raises(HTTPException) as exc:
            tools.checked_call({"name": "discover_rag", "arguments": args}, managed_version="managed-builder-v11")
        assert exc.value.status_code == 409


def test_v11_native_guard_denies_cancelled_turn_without_disclosure(c, original):
    result = original[6]()
    assert result["authorized"] is True
    assert not ({"baseline", "draft", "config", "token"} & result.keys())
    c.portal.call(partial(original[5], state="cancelled"))
    with pytest.raises(HTTPException) as exc:
        original[6]()
    assert exc.value.status_code == 409


def test_v11_protected_managed_target_cannot_recursively_discover(c, original, monkeypatch):
    async def move():
        async with tools.db.SessionLocal() as session:
            row = await session.get(tools.db.BuilderSession, original[0])
            row.agent_id = "platform-builder-protected"
            await session.commit()
    c.portal.call(move)
    async def forbidden(*args, **kwargs):
        pytest.fail("Protected target cannot read a user catalog")
    monkeypatch.setattr(reader, "build_candidates", forbidden)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag", {"query": "source.txt", "generation": "structured_14b_v4"}))
    assert exc.value.status_code == 403


def test_v11_model_has_no_save_or_confirmation_tool():
    for name in ["save_draft", "confirm", "publish", "create_agent"]:
        with pytest.raises(HTTPException):
            tools.checked_call({"name": name, "arguments": {}}, managed_version="managed-builder-v11")


@pytest.mark.parametrize("binding", [
    {"agent_version": "managed-builder-unknown", "planning_policy": "builder-managed-tool-decision-v19"},
    {"agent_version": "managed-builder-v11", "planning_policy": "builder-managed-tool-decision-v18"},
    {"agent_version": "managed-builder-v11"},
    {"planning_policy": "builder-managed-tool-decision-v19"},
])
def test_stored_explicit_bad_profile_never_falls_back_to_legacy(c, original, binding):
    async def alter():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, original[1])
            value = deepcopy(turn.input)
            managed = value["managed_run"]
            managed.pop("agent_version", None)
            managed.pop("planning_policy", None)
            managed.update(binding)
            turn.input = value
            await session.commit()
    c.portal.call(alter)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("read_current_draft", {}))
    assert exc.value.status_code == 409


def test_checked_call_explicit_unknown_version_fails_even_for_read():
    with pytest.raises(HTTPException) as exc:
        tools.checked_call({"name": "read_current_draft", "arguments": {}}, managed_version="managed-builder-unknown")
    assert exc.value.status_code == 409
