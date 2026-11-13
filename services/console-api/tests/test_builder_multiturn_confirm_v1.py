"""Human confirmation guard over real owned SQLite proposals; no inference/save."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from functools import partial

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import null, select, update
from sqlalchemy.orm.attributes import flag_modified
from starlette.requests import Request
from test_builder_multiturn_candidate_v1 import example as candidate_example  # noqa: F401
from test_builder_multiturn_tool_callbacks_v1 import owned as source_owned  # noqa: F401

from ai_contract import builder_human_sources_v1 as sources
from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as native
from console_api import builder_multiturn_candidate_v1 as candidate
from console_api import builder_multiturn_confirm_v1 as confirm
from console_api import builder_multiturn_tool_callbacks_v1 as records
from console_api import builder_sessions as sessions
from console_api import db
from console_api.auth import Operator, Role
from console_api.builder_contracts import DraftPayload, payload_digest


@pytest.fixture
def owned(source_owned):  # noqa: F811 - pytest fixture injection
    return source_owned


def terminal(binding, plan, draft, op):
    profile = native.PROFILES[records.PROFILE]
    evidence = {
        "scope_id": "f" * 64,
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "input_digest": payload_digest(plan),
        "definition_digest": binding["definition_digest"],
        "run_id": binding["run_id"],
        "planning_policy": profile["policy"],
        "fresh_inference": True,
        "postprocessing_repair": False,
        "executes_actions": False,
        "managed_native_calls": 5,
        "context_origin": "managed_run_tool_observations",
        "native_evidence_digests": [str(i) * 64 for i in range(1, 6)],
        "native_grammar_sampling": True,
        "sampling_format": "gbnf-v1",
        "tool_catalog_version": profile["catalog_version"],
        "tool_catalog_digest": profile["catalog_digest"],
        "tool_catalog_bound": True,
        "execution_choice_version": profile["choice_version"],
        "execution_choice_contract_digest": profile["choice_digest"],
        "execution_choice_bound": True,
        "planner_resource_bound": True,
        "native_protocol_bound": True,
        "raw_mapping_bound": True,
        "trajectory_bound": True,
        "candidate_digest": payload_digest(draft),
        **client.bound_resource(binding),
        **client.bound_native(binding),
    }
    return {"protocol": "builder-plan-v1", "decision": "propose", "draft": draft, "question": None, "evidence": evidence}


@pytest.fixture
def prepared(c, owned, candidate_example, monkeypatch):  # noqa: F811 - pytest fixture dependency
    op, bundle, plan, _, body, _, old_change, _ = owned
    _, _, envelope, selection, draft, tools, _, descriptor = candidate_example
    sid, tid = bundle["scope"]["session_id"], bundle["current_turn_id"]
    initial = c.portal.call(partial(records._fresh, sid, tid, body(), op))
    witness = confirm.make_witness(initial, envelope, selection, draft, current_tools=tools)
    changes, calls = {"mode": None}, []

    async def seed():
        async with db.SessionLocal() as s:
            turn = await s.get(db.BuilderConversationTurn, tid)
            value = deepcopy(turn.input)
            value["managed_proposal_witness"] = witness
            turn.input = value
            flag_modified(turn, "input")
            proposal = await sessions.create_proposal(
                sid,
                sessions.ProposalInput(
                    request_id="conversation-" + tid, expected_revision=0, message=plan["message"], draft=DraftPayload.model_validate(draft)
                ),
                op,
                s,
            )
            aid = proposal["action"]["id"]
            action = await s.get(db.BuilderActionRecord, aid)
            action.payload = confirm.bind_action_payload(action.payload, witness)
            action.payload_digest = payload_digest(action.payload)
            turn.state = "completed"
            turn.result = {**terminal(initial["binding"], plan, draft, op), "proposal_action_id": aid}
            await s.commit()
            return aid

    aid = c.portal.call(seed)

    async def change(mode):
        if mode == "history":
            await old_change(mode)
            return
        async with db.SessionLocal() as s:
            action = await s.get(db.BuilderActionRecord, aid)
            target = await s.get(db.BuilderSession, sid)
            turn = await s.get(db.BuilderConversationTurn, tid)
            if mode == "revision":
                target.revision += 1
            elif mode == "pending":
                target.pending_action_id = None
            elif mode == "turn_result":
                value = deepcopy(turn.result)
                value["draft"]["config"]["typed"] = True
                turn.result = value
                flag_modified(turn, "result")
            elif mode == "typed_binding":
                value = deepcopy(turn.input)
                value["managed_run"]["review"]["number"] = True
                turn.input = value
                flag_modified(turn, "input")
            elif mode == "action":
                value = deepcopy(action.payload)
                value["call"]["arguments"]["config"]["typed"] = True
                action.payload = value
                action.payload_digest = payload_digest(value)
                flag_modified(action, "payload")
            elif mode == "action_result":
                action.result = {"unknown": True}
                flag_modified(action, "result")
            elif mode == "witness":
                value = deepcopy(turn.input)
                value["managed_proposal_witness"]["candidate"]["config"]["injected"] = True
                turn.input = value
                flag_modified(turn, "input")
            elif mode == "unknown":
                turn.state = "unknown"
            elif mode == "completed":
                action.state = "completed"
            elif mode == "expired":
                action.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            else:
                raise AssertionError(mode)
            await s.commit()

    async def runtime(request):
        assert request.method == "GET" and request.url.path == "/v1/builder/tool-profiles"
        assert request.headers["Authorization"] == "Bearer current-user-token"
        calls.append(request.url.path)
        if changes["mode"] == "revoked":
            return httpx.Response(403)
        value = deepcopy(descriptor)
        if len(calls) == 2 and changes["mode"] == "readiness":
            value["quality_profile_available"] = False
        if len(calls) == 1 and changes["mode"] in {"revision", "pending", "turn_result", "typed_binding", "action", "witness", "history"}:
            await change(changes["mode"])
        return httpx.Response(200, json=value)

    async def identity(token, who):
        if token != "current-user-token" or who != op or changes["mode"] == "identity":  # noqa: S105 - synthetic fixture
            raise HTTPException(403, "Current human denied")
        return "human:" + op.user

    monkeypatch.setattr(confirm, "_identity", identity)
    monkeypatch.setattr(candidate, "_transport", httpx.MockTransport(runtime))
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": f"/builder/sessions/{sid}/actions/{aid}/confirm",
            "query_string": b"",
            "headers": [(b"x-ai-user-token", b"current-user-token")],
        }
    )

    def invoke(who=None):
        return c.portal.call(partial(confirm.validate_confirmation, sid, aid, request, who or op))

    async def state():
        async with db.SessionLocal() as s:
            action = await s.get(db.BuilderActionRecord, aid)
            target = await s.get(db.BuilderSession, sid)
            versions = list(
                (
                    await s.scalars(
                        select(db.AgentVersion).where(
                            db.AgentVersion.tenant_id == op.tenant, db.AgentVersion.agent_id == bundle["scope"]["agent_id"]
                        )
                    )
                ).all()
            )
            return action.state, target.pending_action_id, target.revision, len(versions)

    return witness, invoke, change, state, changes, calls, aid, op


def test_witness_and_current_confirm_guard_preserve_pending_without_saving(c, prepared):
    witness, invoke, _, state, _, calls, aid, _ = prepared
    before = c.portal.call(state)
    value = invoke()
    assert value["basis"]["candidate_digest"] == witness["candidate_digest"]
    assert value["basis"]["human_confirmation_required"] is True and value["basis"]["executes_actions"] is False
    assert value["cas"]["action_id"] == aid and value["verified_candidate"] == witness["candidate"]
    assert c.portal.call(state) == before == ("pending", aid, witness["scope"]["session_revision"] + 1, 0)
    assert len(calls) == 2


@pytest.mark.parametrize(
    "mode", ["revoked", "readiness", "identity", "revision", "pending", "turn_result", "typed_binding", "action", "witness", "history"]
)
def test_current_permissions_and_late_original_source_changes_reject_without_save(c, prepared, mode):
    _, invoke, _, state, changes, _, _, _ = prepared
    changes["mode"] = mode
    with pytest.raises(HTTPException) as exc:
        invoke()
    assert exc.value.status_code == (403 if mode in {"revoked", "identity"} else 409)
    assert c.portal.call(state)[0] == "pending" and c.portal.call(state)[3] == 0


@pytest.mark.parametrize("mode", ["unknown", "completed", "expired", "action_result"])
def test_unresolved_or_already_closed_proposal_is_not_reconfirmed(c, prepared, mode):
    _, invoke, change, state, _, calls, _, _ = prepared
    c.portal.call(change, mode)
    with pytest.raises(HTTPException) as exc:
        invoke()
    assert exc.value.status_code == 409 and calls == [] and c.portal.call(state)[3] == 0


def test_other_current_human_cannot_confirm_original_witness(prepared):
    _, invoke, _, _, _, calls, _, op = prepared
    with pytest.raises(HTTPException) as exc:
        invoke(Operator("bob", op.tenant, Role.ADMIN))
    assert exc.value.status_code == 403 and calls == []


@pytest.mark.parametrize("field", ["candidate_digest", "turn_id", "confirmable", "source_bundle"])
def test_server_witness_tamper_is_not_sanitized_or_repaired(prepared, field):
    witness = deepcopy(prepared[0])
    if field == "confirmable":
        witness[field] = 0
    elif field == "source_bundle":
        witness[field]["turns"][0]["message"] = "changed source"
    else:
        witness[field] = "0" * 64
    with pytest.raises((HTTPException, sources.SourceError)):
        confirm.checked_witness(witness)


@pytest.mark.parametrize("mutation", ["none", "history", "typed_binding", "action", "revision"])
def test_final_sql_predicate_rejects_late_typed_changes_without_a_save(c, prepared, mutation):
    _, invoke, change, state, _, _, _, _ = prepared
    guard = invoke()
    if mutation != "none":
        c.portal.call(change, mutation)

    async def read_predicate():
        async with db.SessionLocal() as s:
            return await s.scalar(select(confirm.cas_predicate(guard)))

    assert c.portal.call(read_predicate) is (mutation == "none")
    assert c.portal.call(state)[3] == 0


def test_classifier_keeps_v22_guard_required_if_witness_is_missing(c, prepared):
    _, _, _, _, _, _, aid, op = prepared

    async def remove_and_classify():
        async with db.SessionLocal() as s:
            action = await s.get(db.BuilderActionRecord, aid)
            payload = deepcopy(action.payload)
            payload.pop("managed_proposal")
            action.payload = payload
            action.payload_digest = payload_digest(payload)
            flag_modified(action, "payload")
            await s.commit()
        async with db.SessionLocal() as s:
            return await confirm.requires_guard(s, prepared[0]["scope"]["session_id"], aid, op)

    assert c.portal.call(remove_and_classify) is True
    with pytest.raises(HTTPException) as exc:
        prepared[1]()
    assert exc.value.status_code == 409


@pytest.mark.parametrize("storage", ["json_null", "sql_null", "bool", "int"])
def test_sql_nullable_json_source_comparison_does_not_confuse_null_with_bool_or_int(c, prepared, storage):
    """SQL predicate unit, not a forged confirmation/source-validation receipt."""
    witness = prepared[0]
    row_id = witness["source_bundle"]["turns"][0]["turn_id"]

    async def check():
        async with db.SessionLocal() as s:
            value = null() if storage == "sql_null" else None if storage == "json_null" else False if storage == "bool" else 0
            await s.execute(update(db.BuilderConversationTurn).where(db.BuilderConversationTurn.id == row_id).values(result=value))
            await s.commit()
        async with db.SessionLocal() as s:
            return await s.scalar(
                select(confirm._json_condition(db.BuilderConversationTurn.result, None)).where(db.BuilderConversationTurn.id == row_id)
            )

    assert c.portal.call(check) is (storage in {"json_null", "sql_null"})


def test_private_cas_distinguishes_parent_uncommitted_claim_from_pending_without_committing(c, prepared):
    guard = prepared[1]()

    async def claim_only():
        async with db.SessionLocal() as s:
            pending = await s.scalar(select(confirm.cas_predicate(guard)))
            await s.execute(
                update(db.BuilderSession)
                .where(db.BuilderSession.id == guard["basis"]["session_id"])
                .values(revision=guard["cas"]["session_revision"] + 1)
            )
            await s.execute(
                update(db.BuilderActionRecord).where(db.BuilderActionRecord.id == guard["cas"]["action_id"]).values(state="executing")
            )
            claimed = await s.scalar(select(confirm.cas_predicate(guard, after_claim=True)))
            no_longer_pending = await s.scalar(select(confirm.cas_predicate(guard)))
            await s.rollback()
            return pending, claimed, no_longer_pending

    assert c.portal.call(claim_only) == (True, True, False)
    assert c.portal.call(prepared[3])[0] == "pending" and c.portal.call(prepared[3])[3] == 0


@pytest.fixture
def pending_candidate(c, owned, candidate_example):  # noqa: F811 - pytest fixture injection
    op, bundle, _, _, body, _, _, _ = owned
    _, _, envelope, selection, draft, tools, _, _ = candidate_example
    initial = c.portal.call(partial(records._fresh, bundle["scope"]["session_id"], bundle["current_turn_id"], body(), op))
    return op, initial, envelope, selection, draft, {"current_execution": None, "current_tools": tools}


def test_explicit_audit_writer_attaches_only_same_original_turn_and_caller_controls_commit(c, pending_candidate):
    op, initial, envelope, selection, draft, resources = pending_candidate
    sid, tid = initial["bundle"]["scope"]["session_id"], initial["bundle"]["current_turn_id"]

    async def attach(commit):
        async with db.SessionLocal() as s:
            turn = await s.get(db.BuilderConversationTurn, tid)
            witness = await candidate.attach_original_witness(
                s, turn, initial=initial, envelope=envelope, selection=selection, candidate=draft, resources=resources, op=op
            )
            if commit:
                await s.commit()
            else:
                await s.rollback()
            return witness

    first = c.portal.call(partial(attach, False))

    async def persisted():
        async with db.SessionLocal() as s:
            turn = await s.get(db.BuilderConversationTurn, tid)
            target = await s.get(db.BuilderSession, sid)
            actions = list((await s.scalars(select(db.BuilderActionRecord).where(db.BuilderActionRecord.session_id == sid))).all())
            return turn.input.get("managed_proposal_witness"), turn.state, target.pending_action_id, len(actions)

    assert c.portal.call(persisted) == (None, "planning", None, 0)
    second = c.portal.call(partial(attach, True))
    assert first == second
    assert c.portal.call(persisted) == (second, "planning", None, 0)
    assert c.portal.call(partial(attach, True)) == second  # exact idempotent audit, not a second save


@pytest.mark.parametrize("mode", ["none", "revoked", "readiness"])
def test_actual_human_confirm_post_rechecks_after_uncommitted_claim_and_rolls_back_or_saves(c, prepared, mode):
    witness, _, _, state, changes, calls, aid, op = prepared
    changes["mode"] = None if mode == "none" else mode
    sid = witness["scope"]["session_id"]

    async def digest():
        async with db.SessionLocal() as s:
            return (await s.get(db.BuilderActionRecord, aid)).payload_digest

    body = {"payload_digest": c.portal.call(digest)}
    headers = {
        "X-Console-User": op.user,
        "X-Console-Tenant": op.tenant,
        "X-Console-Role": op.role.name,
        "X-AI-User-Token": "current-user-token",
    }
    response = c.post(f"/builder/sessions/{sid}/actions/{aid}/confirm", headers=headers, json=body)
    if mode != "none":
        assert response.status_code == (403 if mode == "revoked" else 409), response.text
        assert c.portal.call(state) == ("pending", aid, witness["scope"]["session_revision"] + 1, 0)
        return
    assert response.status_code == 200, response.text
    assert response.json()["action"]["state"] == "completed" and response.json()["replayed"] is False
    assert c.portal.call(state) == ("completed", None, witness["scope"]["session_revision"] + 2, 1)
    count = len(calls)
    replay = c.post(f"/builder/sessions/{sid}/actions/{aid}/confirm", headers=headers, json=body)
    assert replay.status_code == 200 and replay.json()["replayed"] is True and len(calls) == count
