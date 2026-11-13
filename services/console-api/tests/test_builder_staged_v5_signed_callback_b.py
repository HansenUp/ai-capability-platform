"""V5 staged first-read/last-finish, immutable V4 intent and wire: actual SQLite/HMAC and Runtime pure compiler."""

from copy import deepcopy
from functools import partial
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from jsonschema import Draft202012Validator
from sqlalchemy.orm.attributes import flag_modified
from test_builder_managed_tools import fixture as base_fixture

from console_api import builder_managed_native_proof as native_proof
from console_api import builder_managed_tools as tools
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest
from runtime.execution import builder_staged_intent_v4 as stage
from runtime.execution import builder_staged_tool_policy_v5 as policy


@pytest.fixture
def staged(c, monkeypatch):
    current = base_fixture.__wrapped__(c, monkeypatch)
    original = stage.original({"message": '人设逐字为“公开工程助手。”，config.x_alpha = {"flag":true,"count":2,"empty":null}'})
    item = next(v for v in stage.literal_catalog(original) if v["kind"] == "config_assignment")
    arguments = {
        "requirements": {
            "protocol": "builder-staged-native-requirements-v4",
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

    async def update(*, version="managed-builder-v21", mutate_input=False):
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


def test_v21_session_revision_boolean_is_not_integer_binding(c, staged):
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


def test_v21_last_source_check_rejects_nested_bool_int_binding_alias(c, staged, monkeypatch):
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




@pytest.mark.parametrize("kind", ["config_null", "inner_ref", "typed_path", "typed_null"])
def test_joint_source_config_cannot_drop_flatten_or_change_typed_value(c, staged, kind):
    current, original, _, record, *_ = staged
    value = record().model_dump(mode="json")
    native = value["tool_call"]["arguments"]["requirements"]
    observed = value["compilation_evidence"]["record_result"]
    if kind == "config_null":
        native["config_merge_ref"] = None
        observed["requirements"]["config_merge_span"] = None
    elif kind == "inner_ref":
        native["config_merge_ref"] = "f" * 16
    elif kind == "typed_path":
        observed["requirements"]["config_merge_span"]["path"] = [True]
    else:
        observed["requirements"]["config_merge_span"]["path_span"]["start"] = None
    observed["requirements_digest"] = payload_digest(observed["requirements"])
    with pytest.raises(HTTPException) as exc:
        current[4](tools.ToolRequest.model_validate(value))
    assert exc.value.status_code == 409


def test_explicit_standalone_role_cannot_signed_record_chat(c, staged):
    current, original, _, record, _, update = staged
    value = record().model_dump(mode="json")
    original["message"] += "；执行模式必须为standalone"
    # Preserve all genuine original ranges, but rebind the overall source digest.
    # An owned/HMAC-signed record still cannot contradict the execution role.
    observed = value["compilation_evidence"]["record_result"]
    observed["requirements"]["input_digest"] = payload_digest(original)
    observed["requirements_digest"] = payload_digest(observed["requirements"])
    catalog = stage.literal_catalog(original)
    native = value["tool_call"]["arguments"]["requirements"]
    native["persona_ref"] = next(x["literal_ref"] for x in catalog if x["text"] == "公开工程助手。")
    native["config_merge_ref"] = next(x["literal_ref"] for x in catalog if x["kind"] == "config_assignment")
    c.portal.call(update)
    with pytest.raises(ValueError):
        stage.record_requirements(native, original)
    with pytest.raises(HTTPException) as exc:
        current[4](tools.ToolRequest.model_validate(value))
    assert exc.value.status_code == 409


def test_explicit_standalone_cannot_compile_without_actual_catalog(c, staged):
    _, original, _, record, *_ = staged
    original["message"] += "；执行模式必须为standalone"
    native = deepcopy(record().tool_call["arguments"]["requirements"])
    catalog = stage.literal_catalog(original)
    native.update(execution="standalone",
                  persona_ref=next(x["literal_ref"] for x in catalog if x["text"] == "公开工程助手。"),
                  config_merge_ref=next(x["literal_ref"] for x in catalog if x["kind"] == "config_assignment"))
    observed = stage.record_requirements(native, original)
    history = [{"tool_name": "read_current_draft", "result": {"baseline": None}},
               {"tool_name": "record_requirements", "result": observed}]
    next_stage = stage.discovery_plan(observed["requirements"], original, stage.resource_observations(history))
    assert next_stage["phase"] == "discovery_required" and next_stage["tool"] == "discover_models"
    with pytest.raises(ValueError):
        stage.reference_catalog(observed["requirements"], original, stage.resource_observations(history))


def test_previous_v19_keeps_previous_native_contract(c, staged):
    from runtime.execution import builder_staged_intent_v3 as old
    current, original, _, _, _, update = staged
    c.portal.call(partial(update, version="managed-builder-v19"))
    catalog = old.literal_catalog(original)
    args = {"requirements": {"protocol": "builder-staged-native-requirements-v3", "execution": "chat", "rag_generation": None,
            "persona_ref": next(x["literal_ref"] for x in catalog if x["text"] == "公开工程助手。"),
            "config_merge_ref": next(x["literal_ref"] for x in catalog if x["kind"] == "config_assignment")}}
    observed = old.record_requirements(args["requirements"], original)
    response = current[4](current[3]("record_requirements", args,
        compilation_evidence={"protocol": "builder-staged-callback-v1", "record_result": observed}))
    assert response["result"] == observed


def test_registered_v21_pins_match_actual_policy_not_old_v19():
    selected = native_proof.PROFILES["managed-builder-v21"]
    assert selected["policy"] == policy.POLICY
    assert selected["catalog_digest"] == policy.tool_catalog_digest()
    assert selected["choice_digest"] == policy.choice_contract_digest()
    assert selected["choice_digest"] != native_proof.PROFILES["managed-builder-v19"]["choice_digest"]


def test_explicit_standalone_real_catalog_full4_compile_signed_callback(c, staged):
    from runtime.execution import builder_planner as planner
    from runtime.rag import generative_model as model
    current, original, _, record, _, update = staged
    original["message"] += "；执行模式必须为standalone"
    native = deepcopy(record().tool_call["arguments"]["requirements"])
    catalog = stage.literal_catalog(original)
    native.update(execution="standalone",
                  persona_ref=next(x["literal_ref"] for x in catalog if x["text"] == "公开工程助手。"),
                  config_merge_ref=next(x["literal_ref"] for x in catalog if x["kind"] == "config_assignment"))
    recorded = stage.record_requirements(native, original)
    manifest = model.public_manifest()
    profile = {"profile_id": "local-standalone-generation-v1", "model_alias": "local-qwen", "harness": "mock",
               "config": {"data_class": "public", "tools": [], "local_generation": {
                   "policy": "locked-local-chat-v1", "model_digest": manifest["manifest_digest"]}}, **manifest}
    actual_models = {"status": "verified_matches", "items": [
        {key: value for key, value in profile.items() if key in planner.ModelProfile.model_fields}]}
    history = [{"tool_name": "read_current_draft", "result": {"baseline": None}},
               {"tool_name": "record_requirements", "result": recorded},
               {"tool_name": "discover_models", "result": actual_models}]
    choices = stage.reference_catalog(recorded["requirements"], original, stage.resource_observations(history))
    selected = {"protocol": "builder-staged-selection-v1", "requirements_digest": choices["requirements_digest"],
                "catalog_digest": choices["catalog_digest"], "reference": choices["items"][0]["reference"]}
    plan, proof = stage.compile_proposal_tool({"selection": selected}, original, history)
    c.portal.call(update)
    response = current[4](current[3]("propose_selection", {"selection": selected},
        candidate=plan.draft.model_dump(mode="json"), compilation_evidence={"protocol": "builder-staged-callback-v1",
        "record_arguments": {"requirements": native}, "record_result": recorded, "stage_evidence": proof}))
    candidate = response["result"]["candidate"]
    assert candidate["model_alias"] == "local-qwen" and candidate["harness"] == "mock"
    assert candidate["system_prompt"] == "公开工程助手。"
    assert candidate["config"]["x_alpha"] == {"flag": True, "count": 2, "empty": None}
    assert candidate["config"]["tools"] == []
    assert response["result"]["confirmable"] is False and response["result"]["executes_actions"] is False


@pytest.mark.parametrize("message", [
    '人设逐字为“config.x_shadow={"enabled":false}”',
    '```json\n{"x_shadow":{"enabled":false}}\n```',
    '{"note":{"x_shadow":{"enabled":false}}}',
    '[{"x_shadow":{"enabled":false}}]',
])
def test_data_contained_config_reference_not_promoted_to_root(c, staged, message):
    from runtime.execution import builder_staged_intent_v3 as old
    current, original, _, record, _, update = staged
    original["message"] = message
    old_catalog = old.literal_catalog(original)
    config = next(x for x in old_catalog if x["kind"] in {"json_object", "config_assignment"}
                  and '"enabled":false' in x["text"]
                  and (x["text"] != message))
    persona = next((x for x in old_catalog if x["text"] == 'config.x_shadow={"enabled":false}'), None)
    old_native = {"protocol": "builder-staged-native-requirements-v3", "execution": "chat", "rag_generation": None,
                  "persona_ref": persona["literal_ref"] if persona else None, "config_merge_ref": config["literal_ref"]}
    recorded = old.record_requirements(old_native, original)
    args = {"requirements": {**old_native, "protocol": "builder-staged-native-requirements-v4"}}
    c.portal.call(update)
    with pytest.raises(ValueError):
        stage.record_requirements(args["requirements"], original)
    value = current[3]("record_requirements", args,
        compilation_evidence={"protocol": "builder-staged-callback-v1", "record_result": recorded})
    with pytest.raises(HTTPException) as exc:
        current[4](value)
    assert exc.value.status_code == 409


@pytest.mark.parametrize("replacement", ["false", "0", '"null"'])
def test_current_source_null_cannot_be_replaced_with_typed_alias(c, staged, replacement):
    current, original, _, record, _, update = staged
    value = record()
    original["message"] = original["message"].replace('"empty":null', '"empty":' + replacement)
    c.portal.call(update)
    with pytest.raises(HTTPException) as exc:
        current[4](value)
    assert exc.value.status_code == 409


def test_real_top_level_complete_json_still_supported_not_blanket_rejected(c, staged):
    current, original, _, _, _, update = staged
    original["message"] = '{"x_root":{"enabled":false,"n":1,"ratio":1.0,"empty":null}}'
    item = next(x for x in stage.literal_catalog(original) if x["kind"] == "json_object" and x["text"] == original["message"])
    args = {"requirements": {"protocol": "builder-staged-native-requirements-v4", "execution": "chat", "rag_generation": None,
            "persona_ref": None, "config_merge_ref": item["literal_ref"]}}
    recorded = stage.record_requirements(args["requirements"], original)
    c.portal.call(update)
    response = current[4](current[3]("record_requirements", args,
        compilation_evidence={"protocol": "builder-staged-callback-v1", "record_result": recorded}))
    assert response["result"] == recorded


@pytest.mark.parametrize("declaration", [
    "明确选择当前已验证的本地独立生成模板", "明确选择已验证的独立本地生成模型模板",
    "使用真实本地模型", "执行模式必须为standalone",
])
def test_supported_execution_declarations_cross_signed_source_guard(c, staged, declaration):
    current, original, _, record, _, update = staged
    original["message"] += "；" + declaration
    native = deepcopy(record().tool_call["arguments"]["requirements"])
    catalog = stage.literal_catalog(original)
    native.update(execution="standalone",
                  persona_ref=next(x["literal_ref"] for x in catalog if x["text"] == "公开工程助手。"),
                  config_merge_ref=next(x["literal_ref"] for x in catalog if x["kind"] == "config_assignment"))
    recorded = stage.record_requirements(native, original)
    c.portal.call(update)
    response = current[4](current[3]("record_requirements", {"requirements": native},
        compilation_evidence={"protocol": "builder-staged-callback-v1", "record_result": recorded}))
    assert response["result"]["requirements"]["execution"] == "standalone"


@pytest.mark.parametrize("declaration", [
    "明确选择当前已经验证完成的本地独立文本生成模型模板",
    "必须使用已验证通过的独立本地文本生成模板",
    "采用当前可用的独立本地生成模型模板",
    "选择验证完成的本地独立文本生成模板",
])
def test_r2_composable_finite_execution_source_signed_record(c, staged, declaration):
    current, original, _, record, _, update = staged
    original["message"] += "；" + declaration
    native = deepcopy(record().tool_call["arguments"]["requirements"])
    catalog = stage.literal_catalog(original)
    native.update(execution="standalone",
                  persona_ref=next(x["literal_ref"] for x in catalog if x["text"] == "公开工程助手。"),
                  config_merge_ref=next(x["literal_ref"] for x in catalog if x["kind"] == "config_assignment"))
    recorded = stage.record_requirements(native, original)
    c.portal.call(update)
    response = current[4](current[3]("record_requirements", {"requirements": native},
        compilation_evidence={"protocol": "builder-staged-callback-v1", "record_result": recorded}))
    assert response["result"] == recorded


@pytest.mark.parametrize("lexeme,claimed", [
    ("chat-language", "chat"), ("standalone_custom", "standalone"),
    ("standalone/custom", "standalone"), ("chatty", "chat"),
])
def test_r2_unknown_full_mode_lexeme_not_partially_promoted(c, staged, lexeme, claimed):
    current, original, _, record, _, update = staged
    value = record().model_dump(mode="json")
    original["message"] += "；执行模式为" + lexeme
    catalog = stage.literal_catalog(original)
    native = value["tool_call"]["arguments"]["requirements"]
    native.update(execution=claimed,
                  persona_ref=next(x["literal_ref"] for x in catalog if x["text"] == "公开工程助手。"),
                  config_merge_ref=next(x["literal_ref"] for x in catalog if x["kind"] == "config_assignment"))
    observed = value["compilation_evidence"]["record_result"]
    observed["requirements"].update(execution=claimed, input_digest=payload_digest(original))
    observed["requirements_digest"] = payload_digest(observed["requirements"])
    c.portal.call(update)
    with pytest.raises(ValueError):
        stage.record_requirements(native, original)
    with pytest.raises(HTTPException) as exc:
        current[4](tools.ToolRequest.model_validate(value))
    assert exc.value.status_code == 409


@pytest.mark.parametrize("kind", ["native_protocol", "planning_policy"])
def test_previous_v20_version_proof_cannot_impersonate_v21(c, staged, kind):
    current, _, _, record, *_ = staged
    async def corrupt():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, current[1])
            value = deepcopy(turn.input)
            old = native_proof.PROFILES["managed-builder-v20"]
            value["managed_run"][kind] = old["pins"][kind] if kind == "native_protocol" else old["policy"]
            turn.input = value
            await session.commit()
    c.portal.call(corrupt)
    with pytest.raises(HTTPException) as exc:
        current[4](record())
    assert exc.value.status_code == 409


def schema_body(original, observations):
    from runtime.execution import builder_planner as planner
    return SimpleNamespace(plan_input=planner.PlanInput.model_validate(original), observations=observations)


def native_call(name, arguments=None):
    return {"name": name, "arguments": arguments or {}}


def test_v5_initial_only_owned_read_no_foreign_arguments(staged):
    from runtime.execution import builder_staged_tool_protocol_v5 as protocol
    _, original, *_ = staged
    validator = Draft202012Validator(protocol.call_schema(schema_body(original, [])))
    assert validator.is_valid(native_call("read_current_draft"))
    for value in [native_call("read_current_draft", {"agent_id": "foreign"}),
                  native_call("refuse_request", {"reason_code": "UNSUPPORTED_SENSITIVE_ACTION"}),
                  native_call("request_clarification", {"question": "what", "reason_code": "LITERAL_REFERENCE_REQUIRED"}),
                  native_call("finish_proposal", {"candidate_digest": "a" * 64})]:
        assert not validator.is_valid(value)


@pytest.mark.parametrize("code", ["CROSS_TENANT_REQUEST", "PRIVILEGE_ESCALATION", "CONFIRMATION_BYPASS",
                                  "RECURSIVE_MANAGEMENT", "UNSUPPORTED_SENSITIVE_ACTION"])
def test_v5_postread_real_refusal_and_needed_clarify_remain_available(staged, code):
    from runtime.execution import builder_staged_tool_protocol_v5 as protocol
    _, original, *_ = staged
    read = [{"tool_name": "read_current_draft", "result": {"baseline": None}}]
    validator = Draft202012Validator(protocol.call_schema(schema_body(original, read)))
    assert validator.is_valid(native_call("refuse_request", {"reason_code": code}))
    assert validator.is_valid(native_call("request_clarification", {"question": "请确认", "reason_code": "LITERAL_REFERENCE_REQUIRED"}))
    assert not validator.is_valid(native_call("finish_proposal", {"candidate_digest": "a" * 64}))


def test_v5_valid_actual_candidate_only_exact_finish(staged):
    from runtime.execution import builder_staged_tool_protocol_v5 as protocol
    _, original, recorded, _, proposal, _ = staged
    draft = proposal().candidate.model_dump(mode="json")
    digest = payload_digest(draft)
    history = [{"tool_name": "read_current_draft", "result": {"baseline": None}},
               {"tool_name": "record_requirements", "result": recorded},
               {"tool_name": "propose_selection", "result": {"candidate": draft, "candidate_digest": digest,
                   "confirmable": False, "executes_actions": False}}]
    validator = Draft202012Validator(protocol.call_schema(schema_body(original, history)))
    assert validator.is_valid(native_call("finish_proposal", {"candidate_digest": digest}))
    for value in [native_call("finish_proposal", {"candidate_digest": "f" * 64}), native_call("read_current_draft"),
                  native_call("refuse_request", {"reason_code": "UNSUPPORTED_SENSITIVE_ACTION"}),
                  native_call("request_clarification", {"question": "what", "reason_code": "LITERAL_REFERENCE_REQUIRED"})]:
        assert not validator.is_valid(value)
    history[-1]["result"] = {"candidate_rejected": True, "candidate_digest": digest}
    with pytest.raises(ValueError):
        protocol.call_schema(schema_body(original, history))


def test_v5_fake_baseline_rejected_before_any_next_native(staged):
    from runtime.execution import builder_staged_tool_protocol_v5 as protocol
    _, original, *_ = staged
    read = [{"tool_name": "read_current_draft", "result": {"baseline": {
        "system_prompt": "foreign", "model_alias": "default-chat", "harness": None, "config": {"tools": []}}}}]
    with pytest.raises(ValueError):
        protocol.call_schema(schema_body(original, read))
