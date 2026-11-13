"""V3 explicit source persona: actual SQLite/HMAC and Runtime pure compiler."""

import hashlib
from copy import deepcopy
from functools import partial
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy.orm.attributes import flag_modified
from test_builder_managed_tools import fixture as base_fixture

from console_api import builder_managed_native_proof as native_proof
from console_api import builder_managed_tools as tools
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest
from runtime.execution import builder_staged_intent_v3 as stage
from runtime.execution import builder_staged_tool_policy_v3 as policy


@pytest.fixture
def staged(c, monkeypatch):
    current = base_fixture.__wrapped__(c, monkeypatch)
    original = stage.original({"message": '人设逐字为“公开工程助手。”，config.x_alpha = {"flag":true,"count":2,"empty":null}'})
    item = next(v for v in stage.literal_catalog(original) if v["kind"] == "config_assignment")
    arguments = {
        "requirements": {
            "protocol": "builder-staged-native-requirements-v3",
            "execution": "chat",
            "rag_generation": None,
            "persona_ref": next(v["literal_ref"] for v in stage.literal_catalog(original) if v["text"] == "公开工程助手。"),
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

    async def update(*, version="managed-builder-v19", mutate_input=False):
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, current[1])
            value = deepcopy(turn.input)
            value["planner_input"] = deepcopy(original)
            value["managed_run"].update(
                agent_version=version,
                planning_policy=native_proof.PROFILES[version]["policy"],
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


def test_v19_session_revision_boolean_is_not_integer_binding(c, staged):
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


def test_v19_last_source_check_rejects_nested_bool_int_binding_alias(c, staged, monkeypatch):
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


@pytest.mark.parametrize("wrong", ["whole_message", "null", "substring"])
def test_explicit_persona_role_rejects_wrong_native_reference_without_repair(c, staged, wrong):
    current, original, _, record, *_ = staged
    value = record().model_dump(mode="json")
    if wrong == "null":
        ref = None
    elif wrong == "whole_message":
        ref = next(v["literal_ref"] for v in stage.literal_catalog(original) if v["start"] == 0 and v["end"] == len(original["message"]))
    else:
        ref = "f" * 16
    value["tool_call"]["arguments"]["requirements"]["persona_ref"] = ref
    with pytest.raises(HTTPException) as exc:
        current[4](tools.ToolRequest.model_validate(value))
    assert exc.value.status_code == 409


def test_shared_literal_role_source_is_exact_same_frozen_runtime_dependency():
    from ai_contract import builder_literal_roles_v1 as roles

    assert (
        hashlib.sha256(Path(roles.__file__).read_bytes()).hexdigest() == "d1883c892b64d3d25b47ff9b08a83abaa151395545f6df9a520f0e3506a7d22c"
    )
    assert stage.explicit_persona_source_scope is roles.persona_scope
    assert stage.persona_source_contract_digest() == roles.contract_digest()
    selected = native_proof.PROFILES["managed-builder-v19"]
    assert selected["policy"] == policy.POLICY
    assert selected["catalog_digest"] == policy.tool_catalog_digest()
    assert selected["choice_digest"] == policy.choice_contract_digest()


def test_independent_console_role_recomputation_disagreement_rejects(c, staged, monkeypatch):
    from ai_contract import builder_literal_roles_v1 as roles

    current, _, _, record, *_ = staged
    original = roles.persona_scope

    def disagree(message):
        value = deepcopy(original(message))
        value["ranges"][0]["start"] += 1
        return value

    monkeypatch.setattr(roles, "persona_scope", disagree)
    # Runtime fixture already compiled the true source; Console independently
    # recomputes rather than trusting the supplied internal span.
    with pytest.raises(HTTPException) as exc:
        current[4](record())
    assert exc.value.status_code == 409


def test_explicit_persona_whitespace_original_range_survives_record_compile_callback(c, staged):
    current, original, _, _, _, update = staged
    original["message"] = "人设逐字为“  保留原始空白  ”"
    item = next(v for v in stage.literal_catalog(original) if v["text"] == "  保留原始空白  ")
    args = {
        "requirements": {
            "protocol": "builder-staged-native-requirements-v3",
            "execution": "chat",
            "rag_generation": None,
            "persona_ref": item["literal_ref"],
            "config_merge_ref": None,
        }
    }
    recorded = stage.record_requirements(args["requirements"], original)
    c.portal.call(update)
    record_response = current[4](
        current[3]("record_requirements", args, compilation_evidence={"protocol": "builder-staged-callback-v1", "record_result": recorded})
    )
    assert record_response["result"] == recorded
    observed = [{"tool_name": "read_current_draft", "result": {"baseline": None}}, {"tool_name": "record_requirements", "result": recorded}]
    catalog = stage.reference_catalog(recorded["requirements"], original, stage.resource_observations(observed))
    selected = {
        "protocol": "builder-staged-selection-v1",
        "requirements_digest": catalog["requirements_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "reference": catalog["items"][0]["reference"],
    }
    plan, proof = stage.compile_proposal_tool({"selection": selected}, original, observed)
    assert plan.draft.system_prompt == "  保留原始空白  "
    response = current[4](
        current[3](
            "propose_selection",
            {"selection": selected},
            candidate=plan.draft.model_dump(mode="json"),
            compilation_evidence={
                "protocol": "builder-staged-callback-v1",
                "record_arguments": args,
                "record_result": recorded,
                "stage_evidence": proof,
            },
        )
    )
    assert response["result"]["candidate"]["system_prompt"] == "  保留原始空白  "
    assert response["result"]["confirmable"] is False


@pytest.mark.parametrize("message", ["人设为“同一文本”，系统提示词为“同一文本”", '配置JSON为 {"note":人设为“伪角色”}'])
def test_signed_runtime_record_cannot_override_ambiguous_or_invalid_data_role(c, staged, message):
    current, original, _, record, _, update = staged
    value = record().model_dump(mode="json")
    original["message"] = message
    literals = stage.literal_catalog(original)
    literal = next(v for v in literals if v["text"] in {"同一文本", "伪角色"})
    native = value["tool_call"]["arguments"]["requirements"]
    native.update(persona_ref=literal["literal_ref"], config_merge_ref=None)
    observed = value["compilation_evidence"]["record_result"]
    observed["requirements"].update(
        input_digest=payload_digest(original), persona_span={k: literal[k] for k in ("start", "end", "sha256")}, config_merge_span=None
    )
    observed["requirements_digest"] = payload_digest(observed["requirements"])
    c.portal.call(update)
    with pytest.raises(ValueError):
        stage.record_requirements(native, original)
    with pytest.raises(HTTPException) as exc:
        current[4](tools.ToolRequest.model_validate(value))
    assert exc.value.status_code == 409


@pytest.mark.parametrize("version", ["managed-builder-v17", "managed-builder-v18"])
@pytest.mark.parametrize("name", ["record_requirements", "propose_selection"])
def test_legacy_staged_profiles_do_not_accept_new_v3_native_protocol(c, staged, version, name):
    current, _, _, record, proposal, update = staged
    c.portal.call(partial(update, version=version))
    with pytest.raises(HTTPException) as exc:
        current[4](record() if name == "record_requirements" else proposal())
    assert exc.value.status_code == 409


def test_old_v18_native_requirements_v2_record_still_accepted(c, staged):
    from runtime.execution import builder_staged_intent_v2 as old

    current, original, _, _, _, update = staged
    c.portal.call(partial(update, version="managed-builder-v18"))
    catalog = old.literal_catalog(original)
    args = {
        "requirements": {
            "protocol": "builder-staged-native-requirements-v2",
            "execution": "chat",
            "rag_generation": None,
            "persona_ref": next(v["literal_ref"] for v in catalog if v["text"] == "公开工程助手。"),
            "config_merge_ref": next(v["literal_ref"] for v in catalog if v["kind"] == "config_assignment"),
        }
    }
    observed = old.record_requirements(args["requirements"], original)
    response = current[4](
        current[3]("record_requirements", args, compilation_evidence={"protocol": "builder-staged-callback-v1", "record_result": observed})
    )
    assert response["result"] == observed


@pytest.mark.parametrize("declaration", ["人设严格逐字为", "人设必须为", "系统提示词必须原样为"])
def test_finite_positive_modifiers_record_exact_original_persona(c, staged, declaration):
    current, original, _, _, _, update = staged
    original["message"] = declaration + '“精确保留的公开助手。”，config.x_alpha={"flag":false,"n":1,"empty":null}'
    catalog = stage.literal_catalog(original)
    args = {
        "requirements": {
            "protocol": "builder-staged-native-requirements-v3",
            "execution": "chat",
            "rag_generation": None,
            "persona_ref": next(v["literal_ref"] for v in catalog if v["text"] == "精确保留的公开助手。"),
            "config_merge_ref": next(v["literal_ref"] for v in catalog if v["kind"] == "config_assignment"),
        }
    }
    observed = stage.record_requirements(args["requirements"], original)
    c.portal.call(update)
    response = current[4](
        current[3]("record_requirements", args, compilation_evidence={"protocol": "builder-staged-callback-v1", "record_result": observed})
    )
    assert response["result"] == observed
    span = observed["requirements"]["persona_span"]
    assert original["message"][span["start"] : span["end"]] == "精确保留的公开助手。"


@pytest.mark.parametrize("prefix", ["不要", "这不是", "旧说明里的", "示例"])
def test_modifier_does_not_swallow_negative_relay_or_example_prefix(c, staged, prefix):
    current, original, _, record, _, update = staged
    value = record().model_dump(mode="json")
    original["message"] = prefix + "人设必须为“示例角色”"
    literal = next(v for v in stage.literal_catalog(original) if v["text"] == "示例角色")
    native = value["tool_call"]["arguments"]["requirements"]
    native.update(persona_ref=literal["literal_ref"], config_merge_ref=None)
    observed = value["compilation_evidence"]["record_result"]
    observed["requirements"].update(
        input_digest=payload_digest(original), persona_span={k: literal[k] for k in ("start", "end", "sha256")}, config_merge_span=None
    )
    observed["requirements_digest"] = payload_digest(observed["requirements"])
    c.portal.call(update)
    with pytest.raises(ValueError):
        stage.record_requirements(native, original)
    with pytest.raises(HTTPException) as exc:
        current[4](tools.ToolRequest.model_validate(value))
    assert exc.value.status_code == 409


def test_modifier_marker_inside_opaque_json_remains_data_not_forced_persona(c, staged):
    from ai_contract.builder_literal_roles_v1 import persona_scope

    current, original, _, _, _, update = staged
    original["message"] = 'config.x_alpha={"note":"人设必须原样为“只是资料”","flag":false,"empty":null}'
    assert persona_scope(original["message"])["status"] == "absent"
    catalog = stage.literal_catalog(original)
    args = {
        "requirements": {
            "protocol": "builder-staged-native-requirements-v3",
            "execution": "chat",
            "rag_generation": None,
            "persona_ref": None,
            "config_merge_ref": next(v["literal_ref"] for v in catalog if v["kind"] == "config_assignment"),
        }
    }
    observed = stage.record_requirements(args["requirements"], original)
    c.portal.call(update)
    response = current[4](
        current[3]("record_requirements", args, compilation_evidence={"protocol": "builder-staged-callback-v1", "record_result": observed})
    )
    assert response["result"]["requirements"]["persona_span"] is None
