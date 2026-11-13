"""Cross-layer pure producer/independent Console validator; no model/HTTP."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from functools import partial
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified
from starlette.requests import Request
from test_builder_staged_v8_sources_a import after_read

from ai_contract.builder_managed_transport import HEADER, sign_packet, tool_payload
from console_api import builder_human_source_reader_v1 as reader
from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as native
from console_api import builder_managed_tools as old_route
from console_api import builder_multiturn_v24_service as service
from console_api import capability_catalog, db, gateway_client
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest
from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.execution import builder_multiturn_sources_v2 as human
from runtime.execution import builder_multiturn_tool_sources_v2 as tool_sources
from runtime.execution import builder_staged_tool_policy_v8 as policy
from runtime.execution import builder_staged_tool_protocol_v8 as protocol


@pytest.mark.parametrize(
    "message",
    [
        "请把系统提示词设置为“公开助手”；采用chat执行方式。业务工具设置为none",
        '请把系统提示词设置为“公开助手”；模型别名为local-qwen；harness为"mock"；工具模式为none',
        "请把系统提示词设置为“公开助手”；采用chat执行方式；模型别名mock，执行器mock；工具模式为none",
    ],
)
def test_actual_runtime_record_is_independently_rebuilt(message):
    body, args = after_read(message)
    expected = protocol.record_requirements(args, body)
    assert service.reconstruct_record(body.source_bundle, args, body.plan_input.model_dump(mode="json")) == expected


def test_old_four_field_record_cannot_impersonate_new_source():
    body, args = after_read("采用chat执行方式；工具模式为none")
    del args["selector_source_selection"]
    with pytest.raises(ValueError):
        service.reconstruct_record(body.source_bundle, args, body.plan_input.model_dump(mode="json"))


def test_selector_source_cannot_choose_guessed_execution_before_discovery():
    body, args = after_read("模型别名为local-qwen；工具模式为none")
    args["execution"] = "chat"
    with pytest.raises(ValueError):
        service.reconstruct_record(body.source_bundle, args, body.plan_input.model_dump(mode="json"))


def test_wrong_original_field_ref_or_new_source_is_rejected():
    body, args = after_read("采用chat执行方式；模型别名mock；工具模式为none")
    changed = deepcopy(args)
    changed["selector_source_selection"]["model_alias_ref"] = "f" * 16
    with pytest.raises(ValueError):
        service.reconstruct_record(body.source_bundle, changed, body.plan_input.model_dump(mode="json"))


@pytest.mark.parametrize(
    "message",
    [
        "请把系统提示词设置为“公开助手”；采用chat执行方式；工具模式为none",
        '请把系统提示词设置为“公开助手”；模型别名为local-qwen；harness为"mock"；工具模式为none',
    ],
)
def test_actual_compile_and_independent_full_candidate(message):
    from test_builder_declarative_intent import body as profile_fixture
    from test_builder_staged_v8_sources_a import advance

    from runtime.execution import builder_staged_tool_policy_v8 as policy

    body, args = after_read(message)
    record = protocol.record_requirements(args, body)
    body = advance(body, "record_requirements", args, record)
    models = None
    if record["execution"] == "selector":
        models = profile_fixture().capabilities.models.model_dump(mode="json")
        body = advance(body, "discover_models", {}, models)
    stage = protocol.phase(body)
    chosen = {
        "requirements_digest": record["requirements_digest"],
        "selector_choice_ref": stage["schema"]["properties"]["selector_choice_ref"]["enum"][0],
        "tool_selection": {"mode": "none"},
    }
    candidate, proof = policy.compile_observed_intent(
        {"selection": chosen}, body.plan_input, body.observations, source_bundle=body.source_bundle
    )
    raw_candidate = candidate.model_dump(mode="json") if hasattr(candidate, "model_dump") else candidate
    if "draft" in raw_candidate:
        raw_candidate = raw_candidate["draft"]
    envelope = dict(
        protocol="builder-human-tools-proposal-callback-v1",
        record_arguments=args,
        record_result=record,
        observations=body.observations,
        stage_evidence=proof,
    )
    assert (
        service.validate_candidate(
            body.source_bundle, body.plan_input.model_dump(mode="json"), envelope, chosen, raw_candidate, current_models=models
        )
        == raw_candidate
    )


@pytest.fixture
def owned(c, monkeypatch, request):
    first_message = getattr(request, "param", '人设逐字为“原始工具助手”；工具模式为 selected ["ticket.search"]')
    sid, tid = uuid4().hex + uuid4().hex, uuid4().hex
    op = Operator("alice", "callback-synthetic-" + uuid4().hex, Role.ADMIN)
    token, run_id, definition = "current-user-token", "run_" + uuid4().hex, "d" * 64
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "f" * 64)
    # New service is not yet routed/registered. Prototype metadata registration
    # is local to this synthetic test; it does not alter production maps.
    prototype = service.PROFILE not in client._PROFILE_POLICIES
    if prototype:
        monkeypatch.setitem(client._PROFILE_POLICIES, service.PROFILE, service.POLICY)
        monkeypatch.setattr(client, "_RESOURCE_PROFILES", client._RESOURCE_PROFILES | {service.PROFILE})
    else:
        assert client._PROFILE_POLICIES[service.PROFILE] == service.POLICY
        assert service.PROFILE in client._RESOURCE_PROFILES
    if service.PROFILE not in native.PROFILES:
        assert prototype, "registered profile must have actual native pins"
        monkeypatch.setitem(native.PROFILES, service.PROFILE, {"policy": service.POLICY, "pins": policy.native_protocol_pins()})
    else:
        assert native.PROFILES[service.PROFILE]["pins"] == policy.native_protocol_pins()
    plan = {"message": "执行模式为chat", "history": [], "baseline": None, "capabilities": None}

    async def seed():
        async with db.SessionLocal() as s:
            target = db.BuilderSession(
                id=sid, tenant_id=op.tenant, user_id=op.user, agent_id="callback-target", version="1", revision=2, pending_action_id=None
            )
            s.add(target)
            stamp = datetime.now(UTC)
            for index, ident in enumerate([uuid4().hex, tid], 1):
                request = {
                    "request_id": "request-" + str(index),
                    "message": first_message if index == 1 else plan["message"],
                    "expected_revision": 0,
                    "planning_mode": "managed-runtime-v1",
                }
                value = {
                    **request,
                    "baseline": None,
                    "source_scope": reader.source_scope_for_creation(target, None, claimed_session_revision=index),
                }
                if index == 2:
                    value.update(
                        planner_input=plan,
                        managed_run={
                            "run_id": run_id,
                            "definition_digest": definition,
                            "session_revision": 2,
                            "baseline_digest": payload_digest(None),
                            "agent_version": service.PROFILE,
                            "planning_policy": service.POLICY,
                            "planner_input_digest": payload_digest(plan),
                            "review": {"number": 1},
                            "planner_manifest_digest": "7ce293def6629910b82019a8441580939162ce3142a7659fd999d3890e163a54",
                            "planner_resource_contract_digest": "80d0b27b8b7b129a8b6075cfc5d5be954c760d6b8dd460c2574cd23aba4872c1",
                            **policy.native_protocol_pins(),
                        },
                    )
                s.add(
                    db.BuilderConversationTurn(
                        id=ident,
                        session_id=sid,
                        tenant_id=op.tenant,
                        user_id=op.user,
                        request_id=request["request_id"],
                        input=value,
                        input_digest=payload_digest(request),
                        state="completed" if index == 1 else "planning",
                        result={"decision": "clarify", "question": "执行模式？"} if index == 1 else None,
                        created_at=stamp + timedelta(seconds=index),
                        updated_at=stamp,
                    )
                )
            await s.commit()
        async with db.SessionLocal() as s:
            original_bundle = await reader.read_source_bundle(s, sid, tid, op)
            current_row = await s.get(db.BuilderConversationTurn, tid)
            current_input = deepcopy(current_row.input)
            current_input["managed_run"]["source_bundle_digest"] = original_bundle["bundle_digest"]
            current_row.input = current_input
            flag_modified(current_row, "input")
            await s.commit()
            return original_bundle

    bundle = c.portal.call(seed)
    hc, tc = human.field_catalog(bundle), tool_sources.tool_field_catalog(bundle)
    hs = {"protocol": human.PROTOCOL, "bundle_digest": bundle["bundle_digest"], "catalog_digest": hc["catalog_digest"]}
    for field, value in hc["fields"].items():
        hs[field + "_ref"] = value["items"][0]["field_ref"] if value["status"] == "unique" else None
    ts = {
        "protocol": tool_sources.PROTOCOL,
        "bundle_digest": bundle["bundle_digest"],
        "catalog_digest": tc["catalog_digest"],
        "tools_ref": tc["items"][0]["field_ref"],
    }
    selector_schema = protocol.selectors.source_selection_schema(bundle)
    selected_sources = {k: v["const"] for k, v in selector_schema["properties"].items()}
    args = {
        "human_selection": hs,
        "tools_source_selection": ts,
        "selector_source_selection": selected_sources,
        "execution": "chat",
        "rag_generation": None,
    }
    recorded = policy.record_requirements(args, plan, source_bundle=bundle)

    async def identity(credential, who):
        if credential != token or who != op:
            raise HTTPException(403, "Current identity denied")
        return "human:" + op.user

    monkeypatch.setattr(service, "_identity", identity)
    monkeypatch.setattr(capability_catalog, "_identity", identity)
    gateway_calls = []

    async def gateway(method, path, *, user_token, json, timeout_s):
        assert method == "POST" and path == "/capabilities/search" and user_token == token
        assert json["agent_id"] == "callback-target" and json["agent_version"] == "1" and json["agent_tenant"] == op.tenant
        gateway_calls.append(deepcopy(json))
        spec = LOCAL_TOOLS["ticket.search"].model_dump(mode="json")
        item = {
            "id": spec["capability_id"],
            "name": spec["name"],
            "description": spec["description"],
            "input_schema": spec["input_schema"],
            "risk_level": "read",
            "data_class": "public",
            "system": "local",
            "tenant": op.tenant,
            "decision": "allow",
            "supports_dry_run": spec["supports_dry_run"],
            "requires_idempotency_key": spec["requires_idempotency_key"],
        }
        return httpx.Response(200, json={"items": [item], "degraded": False})

    monkeypatch.setattr(gateway_client, "request", gateway)

    def body(discover=False):
        envelope = {"protocol": service.CALLBACK_PROTOCOL, "record_result": deepcopy(recorded)}
        if discover:
            envelope["record_arguments"] = deepcopy(args)
        return old_route.ToolRequest(
            run_id=run_id,
            call_id=uuid4().hex,
            definition_digest=definition,
            tool_call={
                "name": "discover_tools" if discover else "record_requirements",
                "arguments": {"query": "ticket.search"} if discover else deepcopy(args),
            },
            compilation_evidence=envelope,
        )

    def invoke(value=None, *, proof_mode="valid", who=None):
        value = value or body()
        packet = tool_payload(value.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
        signature = sign_packet(
            packet, tenant=op.tenant, subject="human:bob" if proof_mode == "wrong_user" else "human:alice", session_id=sid
        )
        if proof_mode == "bad":
            signature += "bad"
        headers = {"X-Console-User": op.user, "X-Console-Tenant": op.tenant, "X-Console-Role": op.role.name, "X-AI-User-Token": token}
        if proof_mode != "missing":
            headers[HEADER] = signature
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/",
                "query_string": b"",
                "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
            }
        )
        return c.portal.call(partial(service.execute_callback, sid, tid, value, request, who or op))

    async def change(kind):
        async with db.SessionLocal() as s:
            target = await s.get(db.BuilderSession, sid)
            turn = await s.get(db.BuilderConversationTurn, tid)
            value = deepcopy(turn.input)
            if kind == "unknown":
                turn.state = "unknown"
            elif kind == "pending":
                target.pending_action_id = "original-action"
            elif kind == "revision":
                target.revision += 1
            elif kind == "typed_binding":
                value["managed_run"]["review"] = {"number": True}
            elif kind == "source_pin":
                value["managed_run"]["source_bundle_digest"] = "0" * 64
            elif kind == "history":
                prior = (
                    (
                        await s.execute(
                            select(db.BuilderConversationTurn).where(
                                db.BuilderConversationTurn.session_id == sid, db.BuilderConversationTurn.id != tid
                            )
                        )
                    )
                    .scalars()
                    .one()
                )
                prior.result = {"decision": "clarify", "question": "changed historical assistant data"}
                flag_modified(prior, "result")
            elif kind == "old_profile":
                value["managed_run"].update(agent_version="managed-builder-v21", planning_policy="builder-managed-staged-decision-v5")
            elif kind == "planner_input":
                value["planner_input"]["message"] += " changed"
            else:
                raise AssertionError(kind)
            turn.input = value
            flag_modified(turn, "input")
            await s.commit()

    return op, bundle, plan, recorded, body, invoke, change, gateway_calls


def test_signed_record_with_original_sqlite_human_chain(owned):
    _, bundle, plan, recorded, body, invoke, _, _ = owned
    assert service.reconstruct_record(bundle, body().tool_call["arguments"], plan) == recorded
    assert invoke()["result"] == recorded


@pytest.mark.parametrize("proof", ["bad", "missing", "wrong_user"])
def test_actual_hmac_rejected_before_source_or_tool(owned, proof):
    with pytest.raises(HTTPException) as exc:
        owned[5](proof_mode=proof)
    assert exc.value.status_code == 403


@pytest.mark.parametrize("kind", ["unknown", "pending", "revision", "old_profile", "planner_input", "source_pin", "history"])
def test_actual_original_row_or_binding_change_rejected(c, owned, kind):
    c.portal.call(owned[6], kind)
    with pytest.raises(HTTPException) as exc:
        owned[5]()
    assert exc.value.status_code == 409


def test_signed_real_gateway_tool_catalog_remains_scoped(owned):
    result = owned[5](owned[4](discover=True))["result"]
    assert result["catalog"]["tools"][0]["name"] == "ticket.search"
    assert result["selection_is_authorization"] is False


def test_signed_original_read_returns_only_actual_baseline(owned):
    raw = owned[4]().model_dump(mode="json")
    raw["tool_call"] = {"name": "read_current_draft", "arguments": {}}
    raw["compilation_evidence"] = None
    result = owned[5](old_route.ToolRequest.model_validate(raw))
    assert result["tool_name"] == "read_current_draft"
    assert result["result"] == {"baseline": None}


def test_old_or_unknown_tool_never_falls_back(owned):
    raw = owned[4]().model_dump(mode="json")
    raw["tool_call"] = {"name": "propose_intent", "arguments": {}}
    with pytest.raises(HTTPException) as exc:
        owned[5](old_route.ToolRequest.model_validate(raw))
    assert exc.value.status_code == 409


def test_discovery_cannot_replace_original_record_mode(owned):
    raw = owned[4](discover=True).model_dump(mode="json")
    raw["tool_call"] = {"name": "discover_models", "arguments": {}}
    with pytest.raises(HTTPException) as exc:
        owned[5](old_route.ToolRequest.model_validate(raw))
    assert exc.value.status_code == 409


def test_extra_fifth_source_ref_cannot_bypass_human_mode(owned):
    raw = owned[4]().model_dump(mode="json")
    raw["tool_call"]["arguments"]["execution"] = "selector"
    with pytest.raises(HTTPException) as exc:
        owned[5](old_route.ToolRequest.model_validate(raw))
    assert exc.value.status_code == 409


@pytest.fixture
def actual_proposal(owned):
    from ai_contract import builder_human_sources_v1 as sources
    from runtime.quality import tool_evidence

    op, bundle, plan, record, body, invoke, _, _ = owned
    raw = invoke(body(discover=True))["result"]
    descriptor = {
        "protocol": "builder-current-runtime-tool-profile-v1",
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "profile_id": "local-readonly-tools-v1",
        "rules": deepcopy(tool_evidence.RULES),
        "rules_digest": sources.digest(tool_evidence.RULES),
        "tools": [LOCAL_TOOLS["ticket.search"].model_dump(mode="json")],
        "quality_profile_available": True,
    }
    current = service.candidate_base.tools_from_current_catalog(bundle, raw, descriptor)
    observations = [
        {"tool_name": "read_current_draft", "result": {"baseline": None}},
        {"tool_name": "record_requirements", "result": record},
        {"tool_name": "discover_tools", "result": current},
    ]
    trajectory = [
        {
            "call_id": f"{i + 1:032x}",
            "tool_name": row["tool_name"],
            "arguments": arguments,
            "result": row["result"],
            "request_seq": i * 3 + 1,
            "result_seq": i * 3 + 3,
        }
        for i, (row, arguments) in enumerate(
            zip(observations, [{}, body().tool_call["arguments"], {"query": "ticket.search"}], strict=True)
        )
    ]
    compiler_body = policy.build_input(
        plan,
        observations,
        source_bundle=bundle,
        trajectory=trajectory,
        step=3,
        remaining_tokens=32768,
        remaining_seconds=1800,
        remaining_native_calls=4,
    )
    stage = protocol.phase(compiler_body)
    selection = {
        "requirements_digest": record["requirements_digest"],
        "selector_choice_ref": stage["schema"]["properties"]["selector_choice_ref"]["enum"][0],
        "tool_selection": {
            "mode": "selected",
            "profile_ref": current["profile_ref"],
            "references": [item["reference"] for item in current["items"]],
        },
    }
    output, proof = policy.compile_observed_intent({"selection": selection}, plan, observations, source_bundle=bundle)
    envelope = dict(
        protocol="builder-human-tools-proposal-callback-v1",
        record_arguments=body().tool_call["arguments"],
        record_result=record,
        observations=observations,
        stage_evidence=proof,
    )
    return bundle, plan, envelope, selection, output.draft.model_dump(mode="json"), current


def test_real_gateway_selected_tools_and_native_choice_compile_same_full4(actual_proposal):
    bundle, plan, envelope, selection, draft, tools = actual_proposal
    assert service.validate_candidate(bundle, plan, envelope, selection, draft, current_tools=tools) == draft
    assert draft["config"]["tools"] == ["ticket.search"]


@pytest.mark.parametrize("change", ["candidate", "source_ref", "native_ref", "lowering", "old_record", "pure_catalog", "typed_config"])
def test_candidate_source_selector_and_current_catalog_tamper_rejected(actual_proposal, change):
    bundle, plan, envelope, selection, draft, tools = deepcopy(actual_proposal)
    if change == "candidate":
        draft["system_prompt"] += " repair"
    elif change == "source_ref":
        envelope["record_arguments"]["selector_source_selection"]["model_alias_ref"] = "f" * 16
    elif change == "native_ref":
        selection["selector_choice_ref"] = "f" * 16
    elif change == "lowering":
        envelope["stage_evidence"]["selector_lowering"]["execution_selection"] = "keep_current"
    elif change == "old_record":
        envelope["record_result"]["protocol"] = "builder-staged-native-functions-v6"
    elif change == "pure_catalog":
        envelope["observations"][-1]["result"]["normalization_origin"] = "pure-spec-projection-not-authorization"
    else:
        draft["config"]["tools"] = True
    with pytest.raises((ValueError, HTTPException)):
        service.validate_candidate(bundle, plan, envelope, selection, draft, current_tools=tools)


def test_signed_candidate_attaches_only_original_verified_witness(c, owned, actual_proposal, monkeypatch):
    bundle, plan, envelope, selection, draft, tool_profile = actual_proposal
    resources = {"current_execution": None, "current_tools": tool_profile, "current_models": None}
    reads = []

    async def current(initial, request, op, record):
        reads.append(record["requirements_digest"])
        return deepcopy(resources)

    monkeypatch.setattr(service, "current_resources", current)
    raw = owned[4]().model_dump(mode="json")
    raw.update(
        tool_call={"name": "propose_selection", "arguments": {"selection": selection}}, compilation_evidence=envelope, candidate=draft
    )
    result = owned[5](old_route.ToolRequest.model_validate(raw))
    assert result["result"]["candidate"] == draft and result["result"]["confirmable"] is False
    assert len(reads) == 2

    async def check():
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, bundle["current_turn_id"])
            witness = row.input["managed_proposal_witness"]
            assert service.checked_witness(witness)["candidate"] == draft
            assert row.state == "planning" and row.result is None
            target = await session.get(db.BuilderSession, bundle["scope"]["session_id"])
            assert target.pending_action_id is None and target.revision == bundle["scope"]["session_revision"]
            assert await session.scalar(select(db.AgentVersion.id).where(db.AgentVersion.tenant_id == owned[0].tenant)) is None
            assert await session.scalar(select(db.BuilderActionRecord.id).where(db.BuilderActionRecord.session_id == target.id)) is None

    c.portal.call(check)


@pytest.mark.parametrize("late", ["history", "typed_binding", "current_catalog"])
def test_signed_candidate_late_changes_never_attach_witness(c, owned, actual_proposal, monkeypatch, late):
    bundle, _, envelope, selection, draft, tool_profile = actual_proposal
    calls = []

    async def current(initial, request, op, record):
        calls.append(1)
        if len(calls) == 1 and late != "current_catalog":
            await owned[6](late)
        profile = deepcopy(tool_profile)
        if len(calls) > 1 and late == "current_catalog":
            profile["items"][0]["spec"]["input_schema"] = {"type": "object", "additionalProperties": True}
        return {"current_execution": None, "current_tools": profile, "current_models": None}

    monkeypatch.setattr(service, "current_resources", current)
    raw = owned[4]().model_dump(mode="json")
    raw.update(
        tool_call={"name": "propose_selection", "arguments": {"selection": selection}}, compilation_evidence=envelope, candidate=draft
    )
    with pytest.raises(HTTPException) as exc:
        owned[5](old_route.ToolRequest.model_validate(raw))
    assert exc.value.status_code == 409

    async def check():
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, bundle["current_turn_id"])
            assert "managed_proposal_witness" not in row.input
            assert row.state == "planning" and row.result is None
            assert await session.scalar(select(db.AgentVersion.id).where(db.AgentVersion.tenant_id == owned[0].tenant)) is None

    c.portal.call(check)


def native_terminal(binding, plan, draft, op):
    profile = native.PROFILES[service.PROFILE]
    evidence = dict(
        scope_id="f" * 64,
        tenant_id=op.tenant,
        subject="human:" + op.user,
        input_digest=payload_digest(plan),
        definition_digest=binding["definition_digest"],
        run_id=binding["run_id"],
        planning_policy=profile["policy"],
        fresh_inference=True,
        postprocessing_repair=False,
        executes_actions=False,
        managed_native_calls=5,
        context_origin="managed_run_tool_observations",
        native_evidence_digests=[str(i) * 64 for i in range(1, 6)],
        native_grammar_sampling=True,
        sampling_format="gbnf-v1",
        tool_catalog_version=profile["catalog_version"],
        tool_catalog_digest=profile["catalog_digest"],
        tool_catalog_bound=True,
        execution_choice_version=profile["choice_version"],
        execution_choice_contract_digest=profile["choice_digest"],
        execution_choice_bound=True,
        planner_resource_bound=True,
        native_protocol_bound=True,
        raw_mapping_bound=True,
        trajectory_bound=True,
        candidate_digest=payload_digest(draft),
        **client.bound_resource(binding),
        **client.bound_native(binding),
    )
    return dict(protocol="builder-plan-v1", decision="propose", draft=draft, question=None, evidence=evidence)


@pytest.fixture
def actual_human_chain(c, owned, actual_proposal, monkeypatch):
    from ai_contract import builder_human_sources_v1 as sources
    from console_api import builder_conversation as conversation
    from console_api import builder_multiturn_confirm_v1 as common
    from runtime.quality import tool_evidence

    op, bundle, plan, _, old_body, _, _, _ = owned
    _, _, envelope, selection, draft, _ = actual_proposal
    sid, tid = bundle["scope"]["session_id"], bundle["current_turn_id"]
    calls, mode = [], {"status": 200}
    descriptor = {
        "protocol": "builder-current-runtime-tool-profile-v1",
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "profile_id": "local-readonly-tools-v1",
        "rules": deepcopy(tool_evidence.RULES),
        "rules_digest": sources.digest(tool_evidence.RULES),
        "tools": [LOCAL_TOOLS["ticket.search"].model_dump(mode="json")],
        "quality_profile_available": True,
    }

    async def remote(request):
        assert request.method == "GET" and request.url.path == "/v1/builder/tool-profiles"
        assert request.headers["Authorization"] == "Bearer current-user-token"
        calls.append(request.url.path)
        return httpx.Response(mode["status"], json=deepcopy(descriptor))

    async def identity(credential, who):
        if credential != "current-user-token" or who != op:
            raise HTTPException(403, "Current identity denied")
        return "human:" + op.user

    monkeypatch.setattr(common, "_identity", identity)
    monkeypatch.setattr(service.candidate_base, "_transport", httpx.MockTransport(remote))
    base = old_body()
    tool = old_route.ToolRequest(
        run_id=base.run_id,
        call_id=base.call_id,
        definition_digest=base.definition_digest,
        tool_call={"name": "propose_selection", "arguments": {"selection": selection}},
        candidate=draft,
        compilation_evidence=envelope,
    )
    packet = tool_payload(tool.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
    headers = {
        "X-Console-User": op.user,
        "X-Console-Tenant": op.tenant,
        "X-Console-Role": op.role.name,
        "X-AI-User-Token": "current-user-token",
        HEADER: sign_packet(packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid),
    }

    def callback():
        return c.post(f"/builder/sessions/{sid}/managed-tools/{tid}", headers=headers, json=tool.model_dump(mode="json"))

    async def finalize():
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, tid)
            binding = deepcopy(turn.input["managed_run"])
            body = conversation.TurnInput(**{k: turn.input[k] for k in ("planning_mode", "request_id", "message", "expected_revision")})
        return await conversation.finalize(
            sid,
            tid,
            body,
            "current-user-token",
            op,
            native_terminal(binding, plan, draft, op),
            "completed",
            claimed_session_revision=bundle["scope"]["session_revision"],
        )

    async def inspect():
        async with db.SessionLocal() as session:
            target = await session.get(db.BuilderSession, sid)
            turn = await session.get(db.BuilderConversationTurn, tid)
            actions = list((await session.scalars(select(db.BuilderActionRecord).where(db.BuilderActionRecord.session_id == sid))).all())
            versions = list(
                (
                    await session.scalars(
                        select(db.AgentVersion).where(
                            db.AgentVersion.tenant_id == op.tenant, db.AgentVersion.agent_id == bundle["scope"]["agent_id"]
                        )
                    )
                ).all()
            )
            return {
                "state": turn.state,
                "input": deepcopy(turn.input),
                "result": deepcopy(turn.result),
                "pending": target.pending_action_id,
                "revision": target.revision,
                "actions": [{"id": a.id, "state": a.state, "digest": a.payload_digest, "payload": deepcopy(a.payload)} for a in actions],
                "versions": [
                    {
                        "revision": v.revision,
                        "system_prompt": v.system_prompt,
                        "model_alias": v.model_alias,
                        "harness": v.harness,
                        "config": deepcopy(v.config),
                    }
                    for v in versions
                ],
            }

    def confirm(action, *, token=True):
        current = {k: v for k, v in headers.items() if k != HEADER}
        if not token:
            current.pop("X-AI-User-Token")
        return c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=current, json={"payload_digest": action["digest"]})

    return callback, finalize, inspect, confirm, calls, mode, draft, tid


def test_actual_main_callback_finalize_human_post_once_v24(c, actual_human_chain):
    callback, finalize, inspect, confirm, calls, _, draft, _ = actual_human_chain
    response = callback()
    assert response.status_code == 200, response.text
    pending = c.portal.call(inspect)
    assert pending["actions"] == [] and pending["versions"] == []
    assert pending["input"]["managed_proposal_witness"]["protocol"] == service.WITNESS_PROTOCOL
    c.portal.call(finalize)
    proposed = c.portal.call(inspect)
    action = proposed["actions"][0]
    assert action["payload"]["managed_proposal"] == proposed["input"]["managed_proposal_witness"]
    saved = confirm(action)
    assert saved.status_code == 200, saved.text
    current = c.portal.call(inspect)
    assert current["versions"] == [{"revision": 1, **draft}] and current["pending"] is None
    reads = len(calls)
    replay = confirm(action)
    assert replay.status_code == 200 and replay.json()["replayed"] is True and len(calls) == reads


@pytest.mark.parametrize("denial", ["revoked", "missing_token", "removed_witness"])
def test_actual_human_post_v24_failure_rolls_back_without_fallback(c, actual_human_chain, denial):
    callback, finalize, inspect, confirm, _, mode, _, tid = actual_human_chain
    assert callback().status_code == 200
    c.portal.call(finalize)
    before = c.portal.call(inspect)
    action = before["actions"][0]
    if denial == "revoked":
        mode["status"] = 403
    elif denial == "removed_witness":

        async def remove():
            async with db.SessionLocal() as session:
                row = await session.get(db.BuilderActionRecord, action["id"])
                payload = deepcopy(row.payload)
                payload.pop("managed_proposal")
                row.payload, row.payload_digest = payload, payload_digest(payload)
                flag_modified(row, "payload")
                await session.commit()

        c.portal.call(remove)
        action = c.portal.call(inspect)["actions"][0]
    response = confirm(action, token=denial != "missing_token")
    assert response.status_code == (403 if denial == "revoked" else 401 if denial == "missing_token" else 409), response.text
    after = c.portal.call(inspect)
    assert after["versions"] == [] and after["pending"] == action["id"] and after["revision"] == before["revision"]
    assert after["input"] == before["input"] and after["result"] == before["result"]


def test_parent_facing_missing_witness_is_explicit_safe_409():
    with pytest.raises(HTTPException) as exc:
        service.checked_witness(None)
    assert exc.value.status_code == 409


def test_common_guard_rejects_arbitrary_private_validator():
    from console_api import builder_multiturn_confirm_v1 as common

    with pytest.raises(HTTPException) as exc:
        common.checked_witness({}, version_service=object())
    assert exc.value.status_code == 409
