"""Real SQLite/HMAC, actual catalog adapter with controlled Gateway transport.

No Runtime import in Console production. Tests use Runtime as independent wire
producer; no model, tokenizer, ToolBroker execution or live service qualification.
"""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from functools import partial
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm.attributes import flag_modified
from starlette.requests import Request

from ai_contract.builder_managed_transport import HEADER, sign_packet, tool_payload
from console_api import builder_human_source_reader_v1 as reader
from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as native
from console_api import builder_managed_tools as old_route
from console_api import builder_multiturn_tool_callbacks_v1 as service
from console_api import capability_catalog, db, gateway_client
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest
from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.execution import builder_multiturn_sources_v1 as human
from runtime.execution import builder_multiturn_tool_sources_v1 as tool_sources
from runtime.execution import builder_staged_tool_policy_v6 as policy
from runtime.execution import builder_tool_intent_v1 as tools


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
    args = {"human_selection": hs, "tools_source_selection": ts, "execution": "chat", "rag_generation": None}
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


def test_actual_runtime_record_exactly_reconstructed_and_signed_callback_returns_no_actions(owned):
    _, bundle, plan, recorded, body, invoke, _, _ = owned
    assert service.reconstruct_record(bundle, body().tool_call["arguments"], plan) == recorded
    result = invoke()
    assert result["result"] == recorded and result["result_digest"] == payload_digest(recorded)
    assert result["result"]["record"]["executes_actions"] is False


def test_actual_gateway_adapter_returns_raw_current_scoped_catalog_for_runtime_intersection(owned):
    op, bundle, _, _, body, invoke, _, calls = owned
    result = invoke(body(discover=True))["result"]
    assert len(calls) == 1 and result["catalog"]["tools"][0]["name"] == "ticket.search"
    scope = {
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "session_id": bundle["scope"]["session_id"],
        "agent_id": "callback-target",
        "version": "1",
        "session_revision": 2,
        "baseline_digest": payload_digest(None),
    }
    actual = tools.observe_gateway_catalog(
        result, expected_scope=scope, local_specs=[LOCAL_TOOLS["ticket.search"]], quality_profile_available=True
    )
    assert actual["items"][0]["name"] == "ticket.search" and actual["selection_is_authorization"] is False


@pytest.mark.parametrize("proof", ["bad", "missing", "wrong_user"])
def test_hmac_bad_missing_or_foreign_human_rejected(owned, proof):
    invoke = owned[5]
    with pytest.raises(HTTPException) as exc:
        invoke(proof_mode=proof)
    assert exc.value.status_code == 403


@pytest.mark.parametrize("kind", ["unknown", "pending", "revision", "old_profile", "planner_input", "source_pin", "history"])
def test_wrong_current_state_profile_or_input_rejected(c, owned, kind):
    c.portal.call(owned[6], kind)
    with pytest.raises(HTTPException) as exc:
        owned[5]()
    assert exc.value.status_code == 409


@pytest.mark.parametrize("kind", ["tools_null", "wrong_execution", "record_typed_alias", "extra_catalog_reference", "wrong_query"])
def test_valid_hmac_does_not_authorize_native_or_record_tampering(owned, kind):
    value = owned[4](discover=kind == "wrong_query").model_dump(mode="json")
    if kind == "tools_null":
        value["tool_call"]["arguments"]["tools_source_selection"]["tools_ref"] = None
    elif kind == "wrong_execution":
        value["tool_call"]["arguments"]["execution"] = "standalone"
    elif kind == "record_typed_alias":
        value["compilation_evidence"]["record_result"]["record"]["postprocessing_repair"] = 0
    elif kind == "extra_catalog_reference":
        value["tool_call"]["arguments"]["tools_source_selection"]["profile_ref"] = "f" * 16
    else:
        value["tool_call"]["arguments"]["query"] = "other user tools"
    with pytest.raises(HTTPException) as exc:
        owned[5](old_route.ToolRequest.model_validate(value))
    assert exc.value.status_code == 409


def test_identity_revoked_after_external_catalog_rejects_result(owned, monkeypatch):
    original = service._identity
    calls = 0

    async def changed(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise HTTPException(403, "Revoked current identity")
        return await original(*args)

    monkeypatch.setattr(service, "_identity", changed)
    with pytest.raises(HTTPException) as exc:
        owned[5](owned[4](discover=True))
    assert exc.value.status_code == 403 and len(owned[7]) == 1


def test_late_binding_typed_change_discarded_after_catalog(c, owned, monkeypatch):
    original = service._identity
    calls = 0

    async def changed(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            await owned[6]("typed_binding")
        return await original(*args)

    monkeypatch.setattr(service, "_identity", changed)
    with pytest.raises(HTTPException) as exc:
        owned[5](owned[4](discover=True))
    assert exc.value.status_code == 409


def test_gateway_permission_denial_not_converted_to_candidate_rejection(owned, monkeypatch):
    async def denied(*args, **kwargs):
        return httpx.Response(403, json={"detail": "denied"})

    monkeypatch.setattr(gateway_client, "request", denied)
    with pytest.raises(HTTPException) as exc:
        owned[5](owned[4](discover=True))
    assert exc.value.status_code == 403


def test_callback_has_no_session_action_or_target_creation(c, owned):
    async def counts():
        async with db.SessionLocal() as s:
            return tuple(
                [
                    await s.scalar(select(func.count()).select_from(model))
                    for model in (db.BuilderSession, db.BuilderConversationTurn, db.BuilderActionRecord, db.AgentVersion)
                ]
            )

    before = c.portal.call(counts)
    owned[5]()
    owned[5](owned[4](discover=True))
    assert c.portal.call(counts) == before


@pytest.mark.parametrize("owned", ['人设逐字为“原始工具助手”；工具配置为 {"mode":"selected","names":["ticket.search"]}'], indirect=True)
def test_joint_tool_json_declaration_does_not_become_bad_or_root_generic_config(owned):
    result = owned[5]()["result"]
    assert result["record"]["human_fields"]["fields"]["config_merge"] is None
    assert result["record"]["tool_field"]["request"] == {"mode": "selected", "names": ["ticket.search"]}


@pytest.mark.parametrize(
    "owned",
    [
        '人设逐字为“原始工具助手”；工具配置为 {"mode":"selected","names":["ticket.search"]}；'
        '保留config.x_flags={"enabled":false,"n":1,"ratio":1.0,"empty":null}'
    ],
    indirect=True,
)
def test_joint_tool_json_and_separate_real_config_both_preserve_original_roles(owned):
    result = owned[5]()["result"]
    config = result["record"]["human_fields"]["fields"]["config_merge"]
    assert config == {"x_flags": {"enabled": False, "n": 1, "ratio": 1.0, "empty": None}}
    assert type(config["x_flags"]["enabled"]) is bool and type(config["x_flags"]["ratio"]) is float
    assert "mode" not in config and "names" not in config
    assert result["record"]["tool_field"]["request"] == {"mode": "selected", "names": ["ticket.search"]}
