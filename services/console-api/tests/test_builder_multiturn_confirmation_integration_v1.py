"""Real main callback→finalize→explicit confirm, synthetic compiler/RPC only.

No model output qualification: source/compiler results and native terminal evidence
are synthetic engineering inputs; all source, HMAC, SQL/CAS and save services real.
"""

from copy import deepcopy

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified
from test_builder_multiturn_candidate_v1 import example as candidate_example  # noqa: F401
from test_builder_multiturn_confirm_v1 import terminal
from test_builder_multiturn_tool_callbacks_v1 import owned as source_owned  # noqa: F401

from ai_contract.builder_managed_transport import HEADER, sign_packet, tool_payload
from console_api import builder_conversation as conversation
from console_api import builder_managed_tools as route
from console_api import builder_multiturn_candidate_v1 as candidate
from console_api import builder_multiturn_confirm_v1 as confirm
from console_api import db
from console_api.builder_contracts import payload_digest


@pytest.fixture
def owned(source_owned):  # noqa: F811 - pytest fixture injection
    return source_owned


@pytest.fixture
def chain(c, owned, candidate_example, monkeypatch):  # noqa: F811 - pytest fixture injection
    op, bundle, plan, _, old_body, _, _, _ = owned
    _, _, envelope, selection, draft, _, _, descriptor = candidate_example
    sid, tid = bundle["scope"]["session_id"], bundle["current_turn_id"]
    profile_calls, mode = [], {"status": 200}

    async def remote(request):
        assert request.method == "GET" and request.url.path == "/v1/builder/tool-profiles"
        assert request.headers["Authorization"] == "Bearer current-user-token"
        profile_calls.append(request.url.path)
        return httpx.Response(mode["status"], json=deepcopy(descriptor))

    async def identity(credential, who):
        if credential != "current-user-token" or who != op:
            raise HTTPException(403, "Current human denied")
        return "human:" + op.user

    monkeypatch.setattr(candidate, "_identity", identity)
    monkeypatch.setattr(confirm, "_identity", identity)
    monkeypatch.setattr(candidate, "_transport", httpx.MockTransport(remote))
    base = old_body()
    tool = route.ToolRequest(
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
        async with db.SessionLocal() as s:
            turn = await s.get(db.BuilderConversationTurn, tid)
            binding = deepcopy(turn.input["managed_run"])
            body = conversation.TurnInput(**{k: turn.input[k] for k in ("planning_mode", "request_id", "message", "expected_revision")})
        return await conversation.finalize(
            sid,
            tid,
            body,
            "current-user-token",
            op,
            terminal(binding, plan, draft, op),
            "completed",
            claimed_session_revision=bundle["scope"]["session_revision"],
        )

    async def inspect():
        async with db.SessionLocal() as s:
            target = await s.get(db.BuilderSession, sid)
            turn = await s.get(db.BuilderConversationTurn, tid)
            actions = list((await s.scalars(select(db.BuilderActionRecord).where(db.BuilderActionRecord.session_id == sid))).all())
            versions = list(
                (
                    await s.scalars(
                        select(db.AgentVersion).where(
                            db.AgentVersion.tenant_id == op.tenant, db.AgentVersion.agent_id == bundle["scope"]["agent_id"]
                        )
                    )
                ).all()
            )
            return {
                "turn_state": turn.state,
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

    def human_confirm(action, *, token=True):
        current = {k: v for k, v in headers.items() if k != HEADER}
        if not token:
            current.pop("X-AI-User-Token")
        return c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=current, json={"payload_digest": action["digest"]})

    return callback, finalize, inspect, human_confirm, profile_calls, mode, draft, tid


def test_real_callback_persists_only_witness_then_finalize_binds_payload_then_one_human_save(c, chain):
    callback, finalize, inspect, human_confirm, calls, _, draft, _ = chain
    assert callback().status_code == 200
    planning = c.portal.call(inspect)
    assert planning["turn_state"] == "planning" and planning["actions"] == [] and planning["versions"] == []
    witness = planning["input"]["managed_proposal_witness"]
    assert witness["candidate"] == draft and "current-user-token" not in str(witness)
    result = c.portal.call(finalize)
    assert result["turn"]["state"] == "completed" and result["turn"]["result"]["decision"] == "propose"
    proposed = c.portal.call(inspect)
    assert len(proposed["actions"]) == 1 and proposed["versions"] == []
    action = proposed["actions"][0]
    assert action["payload"]["managed_proposal"] == witness and payload_digest(action["payload"]) == action["digest"]
    saved = human_confirm(action)
    assert saved.status_code == 200, saved.text
    current = c.portal.call(inspect)
    assert current["pending"] is None and current["actions"][0]["state"] == "completed"
    assert current["versions"] == [{"revision": 1, **draft}]
    count = len(calls)
    replay = human_confirm(action)
    assert replay.status_code == 200 and replay.json()["replayed"] is True and len(calls) == count
    assert c.portal.call(inspect)["versions"] == current["versions"]


@pytest.mark.parametrize("denial", ["revoked", "missing_token"])
def test_real_human_confirm_after_valid_native_proposal_rechecks_permissions_and_rolls_back(c, chain, denial):
    callback, finalize, inspect, human_confirm, _, mode, _, _ = chain
    assert callback().status_code == 200
    c.portal.call(finalize)
    proposed = c.portal.call(inspect)
    action = proposed["actions"][0]
    if denial == "revoked":
        mode["status"] = 403
    response = human_confirm(action, token=denial != "missing_token")
    assert response.status_code == (403 if denial == "revoked" else 401)
    after = c.portal.call(inspect)
    assert after["pending"] == action["id"] and after["actions"] == proposed["actions"]
    assert after["revision"] == proposed["revision"] and after["versions"] == []
    assert after["input"] == proposed["input"] and after["result"] == proposed["result"]


def test_finalize_without_original_audit_witness_cannot_construct_unproved_v22_action(c, chain):
    _, finalize, inspect, _, _, _, _, _ = chain
    with pytest.raises(HTTPException) as exc:
        c.portal.call(finalize)
    assert exc.value.status_code == 409
    after = c.portal.call(inspect)
    assert after["turn_state"] == "planning" and after["actions"] == [] and after["pending"] is None and after["versions"] == []


def test_finalize_rejects_changed_original_witness_without_partial_pending_action(c, chain):
    callback, finalize, inspect, _, _, _, _, tid = chain
    assert callback().status_code == 200

    async def tamper():
        async with db.SessionLocal() as s:
            turn = await s.get(db.BuilderConversationTurn, tid)
            value = deepcopy(turn.input)
            value["managed_proposal_witness"]["candidate"]["config"]["injected"] = True
            turn.input = value
            flag_modified(turn, "input")
            await s.commit()

    c.portal.call(tamper)
    with pytest.raises(HTTPException) as exc:
        c.portal.call(finalize)
    assert exc.value.status_code == 409
    after = c.portal.call(inspect)
    assert after["turn_state"] == "planning" and after["actions"] == [] and after["pending"] is None and after["versions"] == []
