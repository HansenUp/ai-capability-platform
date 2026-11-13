"""V25 fixed private provider over immutable record8; no model or live HTTP."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from functools import partial

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified
from starlette.requests import Request
from test_builder_multiturn_v24_service import actual_proposal as proposal_fixture  # noqa: F401
from test_builder_multiturn_v24_service import owned as owned_fixture  # noqa: F401

from ai_contract.builder_managed_transport import HEADER, sign_packet, tool_payload
from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as native
from console_api import builder_managed_tools as route
from console_api import builder_multiturn_v24_service as base
from console_api import builder_multiturn_v25_service as service
from console_api import db
from console_api.builder_contracts import payload_digest
from runtime.assemble.assembler import LOCAL_TOOLS


@pytest.fixture
def owned(owned_fixture):  # noqa: F811 - pytest fixture injection
    return owned_fixture


@pytest.fixture
def actual_proposal(proposal_fixture):  # noqa: F811 - pytest fixture injection
    return proposal_fixture


@pytest.fixture
def new_owned(c, owned, actual_proposal):  # noqa: F811
    op, bundle, plan, record, old_body, _, _, _ = owned

    async def seed():
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, bundle["current_turn_id"])
            value = deepcopy(row.input)
            value["managed_run"].update(
                agent_version=service.PROFILE, planning_policy=service.POLICY, native_protocol=service.NATIVE_PROTOCOL
            )
            row.input = value
            flag_modified(row, "input")
            await session.commit()

    c.portal.call(seed)

    def invoke(value=None, *, proof="valid", target_service=service):
        value = value or old_body()
        packet = tool_payload(
            value.model_dump(mode="json"),
            session_id=bundle["scope"]["session_id"],
            turn_id=bundle["current_turn_id"],
            operator_role=op.role.name,
        )
        signature = sign_packet(packet, tenant=op.tenant, subject="human:" + op.user, session_id=bundle["scope"]["session_id"])
        if proof == "bad":
            signature += "bad"
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/",
                "query_string": b"",
                "headers": [(HEADER.lower().encode(), signature.encode()), (b"x-ai-user-token", b"current-user-token")],
            }
        )
        return c.portal.call(
            partial(target_service.execute_callback, bundle["scope"]["session_id"], bundle["current_turn_id"], value, request, op)
        )

    return op, bundle, plan, record, old_body, invoke, actual_proposal


def test_v25_record_stays_exact_v8_while_native_scope_is_v9(new_owned):
    _, _, _, record, _, invoke, _ = new_owned
    assert service.RECORD_PROTOCOL == base.NATIVE_PROTOCOL == "builder-staged-native-functions-v8"
    assert service.NATIVE_PROTOCOL == "builder-staged-native-functions-v9"
    assert invoke()["result"] == record and record["protocol"] == service.RECORD_PROTOCOL
    assert base._ACTIVE_VERSION.get() is base._V24_PROVIDER


def test_v24_cannot_read_v25_binding_and_no_context_leaks(new_owned):
    invoke = new_owned[5]
    with pytest.raises(HTTPException) as exc:
        invoke(target_service=base)
    assert exc.value.status_code == 409
    assert invoke()["result"]["protocol"] == service.RECORD_PROTOCOL
    assert base._ACTIVE_VERSION.get() is base._V24_PROVIDER


def test_bad_hmac_is_not_reinterpreted_by_new_version(new_owned):
    with pytest.raises(HTTPException) as exc:
        new_owned[5](proof="bad")
    assert exc.value.status_code == 403


def test_only_fixed_private_provider_identity_can_activate():
    forged = base._VersionProvider(service.PROFILE, service.POLICY, service.NATIVE_PROTOCOL)
    with pytest.raises(HTTPException) as exc:
        with base._version_scope(forged):
            raise AssertionError("arbitrary provider reached")
    assert exc.value.status_code == 409
    assert base._ACTIVE_VERSION.get() is base._V24_PROVIDER


async def test_concurrent_v24_v25_tasks_and_exception_restore_context():
    gate = asyncio.Event()

    async def observe():
        before = base._ACTIVE_VERSION.get().profile
        await gate.wait()
        return before, base._ACTIVE_VERSION.get().profile

    new = asyncio.create_task(service._async(observe))
    old = asyncio.create_task(observe())
    await asyncio.sleep(0)
    gate.set()
    assert await new == (service.PROFILE, service.PROFILE)
    assert await old == (base.PROFILE, base.PROFILE)
    assert base._ACTIVE_VERSION.get() is base._V24_PROVIDER

    async def failure():
        assert base._ACTIVE_VERSION.get() is base._V25_PROVIDER
        raise ValueError("fixed synthetic failure")

    with pytest.raises(ValueError):
        await service._async(failure)
    assert base._ACTIVE_VERSION.get() is base._V24_PROVIDER


def test_v25_signed_candidate_attaches_scoped_original_witness(c, new_owned, monkeypatch):
    _, bundle, _, _, old_body, invoke, proposal = new_owned
    _, _, envelope, selection, draft, tools = proposal

    async def resources(initial, request, op, record):
        return {"current_execution": None, "current_tools": deepcopy(tools), "current_models": None}

    monkeypatch.setattr(base, "current_resources", resources)
    raw = old_body().model_dump(mode="json")
    raw.update(
        tool_call={"name": "propose_selection", "arguments": {"selection": selection}}, compilation_evidence=envelope, candidate=draft
    )
    result = invoke(route.ToolRequest.model_validate(raw))
    assert result["result"]["candidate"] == draft

    async def check():
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, bundle["current_turn_id"])
            witness = row.input["managed_proposal_witness"]
            assert service.checked_witness(witness)["managed_run"]["agent_version"] == service.PROFILE
            with pytest.raises(HTTPException):
                base.checked_witness(witness)
            assert witness["witness_digest"] == payload_digest({k: v for k, v in witness.items() if k != "witness_digest"})
            assert row.state == "planning" and row.result is None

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
def actual_human_chain(c, new_owned, monkeypatch):
    from ai_contract import builder_human_sources_v1 as sources
    from console_api import builder_conversation as conversation
    from console_api import builder_multiturn_confirm_v1 as common
    from runtime.quality import tool_evidence

    op, bundle, plan, _, old_body, _, actual_proposal_value = new_owned
    _, _, envelope, selection, draft, _ = actual_proposal_value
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
    monkeypatch.setattr(base.candidate_base, "_transport", httpx.MockTransport(remote))
    original_body = old_body()
    tool = route.ToolRequest(
        run_id=original_body.run_id,
        call_id=original_body.call_id,
        definition_digest=original_body.definition_digest,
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


def test_actual_main_callback_finalize_human_post_once_v25(c, actual_human_chain):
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
def test_actual_human_post_v25_failure_rolls_back_without_fallback(c, actual_human_chain, denial):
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


@pytest.mark.parametrize(
    "field,value",
    [
        ("agent_version", "managed-builder-v24"),
        ("planning_policy", "builder-managed-staged-decision-v8"),
        ("native_protocol", "builder-staged-native-functions-v8"),
    ],
)
def test_v25_fresh_scope_rejects_cross_profile_policy_or_native_proof(c, new_owned, field, value):
    _, bundle, _, _, _, invoke, _ = new_owned

    async def change():
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, bundle["current_turn_id"])
            current = deepcopy(row.input)
            current["managed_run"][field] = value
            row.input = current
            flag_modified(row, "input")
            await session.commit()

    c.portal.call(change)
    with pytest.raises(HTTPException) as exc:
        invoke()
    assert exc.value.status_code == 409
    assert base._ACTIVE_VERSION.get() is base._V24_PROVIDER


def test_human_confirm_cannot_use_old_native_terminal_evidence(c, actual_human_chain):
    callback, finalize, inspect, confirm, _, _, _, tid = actual_human_chain
    assert callback().status_code == 200
    c.portal.call(finalize)
    proposed = c.portal.call(inspect)

    async def tamper():
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, tid)
            changed = deepcopy(row.result)
            changed["evidence"]["native_protocol"] = "builder-staged-native-functions-v8"
            row.result = changed
            flag_modified(row, "result")
            await session.commit()

    c.portal.call(tamper)
    response = confirm(proposed["actions"][0])
    assert response.status_code == 409
    current = c.portal.call(inspect)
    assert current["versions"] == [] and current["pending"] == proposed["pending"]
    assert current["revision"] == proposed["revision"]
