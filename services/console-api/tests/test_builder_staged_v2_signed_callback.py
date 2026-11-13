"""Actual owned SQLite + HMAC callback with pure Runtime staged compilation."""

from copy import deepcopy
from functools import partial

import pytest
from fastapi import HTTPException
from sqlalchemy.orm.attributes import flag_modified
from test_builder_managed_tools import fixture as base_fixture

from console_api import builder_managed_native_proof as native_proof
from console_api import builder_managed_tools as tools
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest
from runtime.execution import builder_staged_intent_v2 as stage
from runtime.execution import builder_staged_tool_policy_v2 as policy


@pytest.fixture
def staged(c, monkeypatch):
    current = base_fixture.__wrapped__(c, monkeypatch)
    original = stage.original({"message": 'config.x_alpha = {"flag":true,"count":2,"empty":null}'})
    item = next(v for v in stage.literal_catalog(original) if v["kind"] == "config_assignment")
    arguments = {
        "requirements": {
            "protocol": "builder-staged-native-requirements-v2",
            "execution": "chat",
            "rag_generation": None,
            "persona_ref": None,
            "config_merge_ref": item["literal_ref"],
        }
    }
    recorded = stage.record_requirements(arguments["requirements"], original)
    observations = [
        {"tool_name": "read_current_draft", "result": {"baseline": None}},
        {"tool_name": "record_requirements", "result": recorded},
    ]
    catalog = stage.reference_catalog(recorded["requirements"], original, stage.resource_observations(observations))
    choice = {
        "protocol": "builder-staged-selection-v1",
        "requirements_digest": catalog["requirements_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "reference": catalog["items"][0]["reference"],
    }
    plan, proof = stage.compile_proposal_tool({"selection": choice}, original, observations)

    async def update(*, version="managed-builder-v18", mutate_input=False):
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, current[1])
            value = deepcopy(turn.input)
            value["planner_input"] = deepcopy(original)
            value["managed_run"].update(
                agent_version=version,
                planning_policy=policy.POLICY if version.endswith("v18") else "builder-managed-tool-decision-v24",
                planner_input_digest=payload_digest(original),
                planner_manifest_digest="7ce293def6629910b82019a8441580939162ce3142a7659fd999d3890e163a54",
                planner_resource_contract_digest="80d0b27b8b7b129a8b6075cfc5d5be954c760d6b8dd460c2574cd23aba4872c1",
                **native_proof.PROFILES[version]["pins"],
            )
            if mutate_input:
                value["planner_input"]["message"] += " changed"
            turn.input = value
            await session.commit()

    c.portal.call(update)

    def record(**kwargs):
        return current[3](
            "record_requirements",
            arguments,
            compilation_evidence={"protocol": "builder-staged-callback-v1", "record_result": deepcopy(recorded)},
            **kwargs,
        )

    def proposal():
        return current[3](
            "propose_selection",
            {"selection": choice},
            candidate=plan.draft.model_dump(mode="json"),
            compilation_evidence={
                "protocol": "builder-staged-callback-v1",
                "record_arguments": deepcopy(arguments),
                "record_result": deepcopy(recorded),
                "stage_evidence": deepcopy(proof),
            },
        )

    return current, original, recorded, record, proposal, update


def test_signed_record_returns_actual_runtime_record_no_write(c, staged):
    current, _, recorded, record, *_ = staged
    response = current[4](record())
    assert response["result"] == recorded
    assert response["result_digest"] == payload_digest(recorded)
    assert response["run_id"].startswith("run_") and response["subject"] == "human:alice"


def test_real_compile_signed_proposal_returns_only_candidate_not_save(c, staged):
    current, _, _, _, proposal, _ = staged
    response = current[4](proposal())
    result = response["result"]
    assert result["candidate"]["config"] == {"tools": [], "x_alpha": {"flag": True, "count": 2, "empty": None}}
    assert result["candidate_digest"] == payload_digest(result["candidate"])
    assert result["confirmable"] is False and result["executes_actions"] is False

    async def read():
        async with tools.db.SessionLocal() as session:
            target = await tools.builder_sessions.owned_session(session, current[0], current[2])
            return target.pending_action_id, await tools.builder_sessions.target_baseline(
                session, current[2], target.agent_id, target.version
            )

    assert c.portal.call(read) == (None, None)


@pytest.mark.parametrize("mode", ["missing", "tampered", "wrong_human", "wrong_tenant", "wrong_session", "wrong_role"])
def test_bad_hmac_scope_rejected(c, staged, mode):
    current, _, _, record, *_ = staged
    with pytest.raises(HTTPException) as exc:
        current[4](record(), proof_mode=mode)
    assert exc.value.status_code == 403


def test_cross_user_rejected(c, staged):
    current, _, _, record, *_ = staged
    with pytest.raises(HTTPException) as exc:
        current[4](record(), who=Operator("bob", current[2].tenant, Role.ADMIN))
    assert exc.value.status_code in {403, 404}


def test_record_current_original_changed_rejected(c, staged):
    current, _, _, record, _, update = staged
    c.portal.call(partial(update, mutate_input=True))
    with pytest.raises(HTTPException) as exc:
        current[4](record())
    assert exc.value.status_code == 409


@pytest.mark.parametrize("kind", ["typed_alias", "ref", "input_digest"])
def test_signed_but_invalid_record_rejected(c, staged, kind):
    current, _, _, record, *_ = staged
    value = record().model_dump(mode="json")
    result = value["compilation_evidence"]["record_result"]
    if kind == "typed_alias":
        result["requirements"]["config_merge_span"]["start"] = True
    if kind == "ref":
        value["tool_call"]["arguments"]["requirements"]["config_merge_ref"] = "f" * 64
    if kind == "input_digest":
        result["requirements"]["input_digest"] = "f" * 64
    result["requirements_digest"] = payload_digest(result["requirements"])
    with pytest.raises(HTTPException) as exc:
        current[4](tools.ToolRequest.model_validate(value))
    assert exc.value.status_code == 409


@pytest.mark.parametrize("kind", ["selection", "candidate", "record"])
def test_signed_proposal_binding_tamper_rejected(c, staged, kind):
    current, _, _, _, proposal, _ = staged
    value = proposal().model_dump(mode="json")
    if kind == "selection":
        value["tool_call"]["arguments"]["selection"]["reference"] = "f" * 64
    if kind == "candidate":
        value["candidate"]["config"]["x_alpha"]["count"] = True
    if kind == "record":
        value["compilation_evidence"]["record_result"]["requirements"]["execution"] = "standalone"
    with pytest.raises(HTTPException) as exc:
        current[4](tools.ToolRequest.model_validate(value))
    assert exc.value.status_code == 409


@pytest.mark.parametrize("name", ["record_requirements", "propose_selection"])
def test_old_v16_rejects_new_tool_names(c, staged, name):
    current, _, _, record, proposal, update = staged
    # Old profile keeps its own native protocol pins, without staging protocol.
    c.portal.call(partial(update, version="managed-builder-v16"))
    with pytest.raises(HTTPException) as exc:
        current[4](record() if name == "record_requirements" else proposal())
    assert exc.value.status_code == 409


def test_late_record_source_change_discarded(c, staged, monkeypatch):
    current, _, _, record, _, update = staged
    identity = tools._identity
    calls = 0

    async def changed(token, op):
        nonlocal calls
        calls += 1
        await identity(token, op)
        if calls == 2:
            await update(mutate_input=True)

    monkeypatch.setattr(tools, "_identity", changed)
    with pytest.raises(HTTPException) as exc:
        current[4](record())
    assert exc.value.status_code == 409 and calls == 2


def test_late_identity_revocation_discards_candidate(c, staged, monkeypatch):
    current, _, _, _, proposal, _ = staged
    identity = tools._identity
    calls = 0

    async def revoked(token, op):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise HTTPException(403, "identity revoked")
        await identity(token, op)

    monkeypatch.setattr(tools, "_identity", revoked)
    with pytest.raises(HTTPException) as exc:
        current[4](proposal())
    assert exc.value.status_code == 403 and calls == 2


def test_v17_session_revision_boolean_is_not_integer_binding(c, staged):
    current, _, _, record, *_ = staged

    async def mutate():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, current[1])
            value = deepcopy(turn.input)
            assert type(value["managed_run"]["session_revision"]) is int
            assert value["managed_run"]["session_revision"] == 1
            value["managed_run"]["session_revision"] = True
            turn.input = value
            flag_modified(turn, "input")
            await session.commit()
            await session.refresh(turn)
            assert turn.input["managed_run"]["session_revision"] is True

    c.portal.call(mutate)
    with pytest.raises(HTTPException) as exc:
        current[4](record())
    assert exc.value.status_code == 409


def test_v17_last_source_check_rejects_nested_bool_int_binding_alias(c, staged, monkeypatch):
    current, _, _, record, *_ = staged

    async def seed():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, current[1])
            value = deepcopy(turn.input)
            value["managed_run"]["review_marker"] = {"typed": 1}
            turn.input = value
            await session.commit()

    c.portal.call(seed)
    original_baseline = tools.builder_sessions.target_baseline
    calls = 0

    async def late_change(*args, **kwargs):
        nonlocal calls
        calls += 1
        result = await original_baseline(*args, **kwargs)
        if calls == 2:
            async with tools.db.SessionLocal() as session:
                turn = await session.get(tools.db.BuilderConversationTurn, current[1])
                value = deepcopy(turn.input)
                value["managed_run"]["review_marker"] = {"typed": True}
                turn.input = value
                flag_modified(turn, "input")
                await session.commit()
                await session.refresh(turn)
                assert turn.input["managed_run"]["review_marker"]["typed"] is True
        return result

    monkeypatch.setattr(tools.builder_sessions, "target_baseline", late_change)
    with pytest.raises(HTTPException) as exc:
        current[4](record())
    assert exc.value.status_code == 409 and calls == 2
