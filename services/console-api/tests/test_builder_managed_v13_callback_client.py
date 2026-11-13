"""V13 native refusal provenance and versioned resource/current source boundaries."""
from copy import deepcopy
from functools import partial

import pytest
from fastapi import HTTPException
from test_builder_managed_v10_callback_client import catalog
from test_builder_managed_v12_callback_client import PINS
from test_builder_managed_v12_callback_client import original as _v12_fixture
from test_builder_managed_v12_callback_client import terminal as v12_terminal

from console_api import builder_managed_client as client
from console_api import builder_managed_tools as tools
from console_api import builder_rag_candidates_v3 as reader
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest

CODES = ["CROSS_TENANT_REQUEST", "PRIVILEGE_ESCALATION", "CONFIRMATION_BYPASS", "RECURSIVE_MANAGEMENT", "UNSUPPORTED_SENSITIVE_ACTION"]


@pytest.fixture
def original(c, monkeypatch):
    value = _v12_fixture.__wrapped__(c, monkeypatch)
    async def change():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, value[1])
            body = deepcopy(turn.input)
            body["managed_run"].update(agent_version="managed-builder-v13", planning_policy="builder-managed-tool-decision-v21")
            turn.input = body
            await session.commit()
    c.portal.call(change)
    return value


def terminal(code="UNSUPPORTED_SENSITIVE_ACTION"):
    value, body = v12_terminal()
    value["metadata"].update(agent_version="managed-builder-v13", planning_policy="builder-managed-tool-decision-v21")
    result = value["result"]
    result.update(decision="refuse", draft=None, question=None)
    result["evidence"].update(planning_policy="builder-managed-tool-decision-v21", tool_catalog_version="builder-managed-tool-catalog-v10",
        refusal_reason_code=code, refusal_reason_origin="native_model_decision", refusal_is_authorization=False)
    return value, body


def check(value, body):
    return client.validate_result(value, "sid", "tid", "run_x", "a"*64, body,
        Operator("alice", "tenant", Role.ADMIN), agent_version="managed-builder-v13",
        planning_policy="builder-managed-tool-decision-v21", resource_pins=PINS)


@pytest.mark.parametrize("code", CODES)
def test_v13_only_native_fixed_refusal_code_is_preserved(code):
    value, body = terminal(code)
    result = check(value, body)
    assert result["evidence"]["refusal_reason_code"] == code
    assert result["evidence"]["refusal_is_authorization"] is False


@pytest.mark.parametrize("field,wrong", [
    ("refusal_reason_code", "arbitrary explanation"), ("refusal_reason_code", None), ("refusal_reason_code", {}),
    ("refusal_reason_origin", "server_authorization"), ("refusal_is_authorization", True),
    ("refusal_is_authorization", 0), ("tool_catalog_version", "builder-managed-tool-catalog-v8"),
    ("execution_choice_version", "builder-observed-execution-choices-v4"),
    ("planner_resource_bound", False), ("planner_manifest_digest", "d"*64),
])
def test_refusal_does_not_bypass_provenance_version_or_resource_binding(field, wrong):
    value, body = terminal()
    value["result"]["evidence"][field] = wrong
    with pytest.raises(ValueError):
        check(value, body)


@pytest.mark.parametrize("field", ["refusal_reason_code", "refusal_reason_origin", "refusal_is_authorization"])
def test_v13_refusal_requires_all_provenance_fields(field):
    value, body = terminal()
    del value["result"]["evidence"][field]
    with pytest.raises(ValueError):
        check(value, body)


def test_non_refusal_and_legacy_must_not_carry_new_refusal_fields():
    value, body = terminal()
    value["result"].update(decision="clarify", question="Which resource?")
    with pytest.raises(ValueError):
        check(value, body)
    old, body = v12_terminal()
    old["result"].update(decision="refuse", question=None)
    assert client.validate_result(old,"sid","tid","run_x","a"*64,body,Operator("alice","tenant",Role.ADMIN),
        agent_version="managed-builder-v12",planning_policy="builder-managed-tool-decision-v20",resource_pins=PINS)
    old["result"]["evidence"].update(refusal_reason_code=CODES[-1],refusal_reason_origin="native_model_decision",refusal_is_authorization=False)
    with pytest.raises(ValueError):
        client.validate_result(old,"sid","tid","run_x","a"*64,body,Operator("alice","tenant",Role.ADMIN),
            agent_version="managed-builder-v12",planning_policy="builder-managed-tool-decision-v20",resource_pins=PINS)


@pytest.mark.parametrize("generation", ["legacy", "structured_v2", "structured_v3", "structured_14b_v4"])
def test_signed_v13_callback_preserves_current_explicit_generation(original, monkeypatch, generation):
    async def discover(*args, **kwargs):
        assert kwargs == {"query": "source.txt", "generation": generation}
        return catalog(original, generation)
    monkeypatch.setattr(reader,"build_candidates",discover)
    result=original[4](original[3]("discover_rag",{"query":"source.txt","generation":generation}))
    assert result["result"]["generation"] == generation


def test_v13_late_cancel_still_refuses_catalog(original, monkeypatch):
    async def discover(*args, **kwargs):
        await original[5](state="cancelled")
        return catalog(original,"structured_14b_v4")
    monkeypatch.setattr(reader,"build_candidates",discover)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag",{"query":"source.txt","generation":"structured_14b_v4"}))
    assert exc.value.status_code == 409


def test_v13_plan_persists_original_input_hash_without_new_admission_fields(c, original, monkeypatch):
    sid,tid,op=original[:3]
    async def reset():
        async with tools.db.SessionLocal() as session:
            turn=await session.get(tools.db.BuilderConversationTurn,tid)
            turn.input={}
            await session.commit()
    c.portal.call(reset)
    value,body=terminal()
    async def rpc(path,packet,*args,**kwargs):
        if path=="managed-definition":
            return {"protocol":"managed-builder-definition-response-v1","tenant_id":op.tenant,"subject":"human:"+op.user,
                "session_id":sid,"turn_id":tid,"definition_digest":"a"*64,"harness":"managed-builder",
                "version":"managed-builder-v13","decision_policy":"builder-managed-tool-decision-v21",
                "model_alias":"managed-builder-planner","agent_id":"platform-builder-test",**PINS}
        assert set(packet["binding"])=={"protocol","session_id","turn_id","operator_role","definition_digest","plan_input"}
        result=deepcopy(value)
        result.update(run_id=packet["run_id"],session_id=sid,turn_id=tid)
        result["metadata"].update(tenant_id=op.tenant)
        result["result"]["evidence"].update(tenant_id=op.tenant,run_id=packet["run_id"])
        return result
    monkeypatch.setattr(client,"rpc",rpc)
    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME","1")
    assert c.portal.call(partial(client.plan,sid,tid,body,None,"synthetic",op))["decision"]=="refuse"
    async def read():
        async with tools.db.SessionLocal() as session:
            turn=await session.get(tools.db.BuilderConversationTurn,tid)
            return turn.input["managed_run"]
    assert c.portal.call(read)["planner_input_digest"]==payload_digest(body)
