"""Real Console ASGI + SQLite, signed synthetic private Runtime transport. No native model."""

import json
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from test_builder_managed_v12_callback_client import PINS
from test_builder_managed_v14_native_client import BODY, terminal

from ai_contract.builder_managed_transport import HEADER, verify_packet
from console_api import builder_conversation as conversation
from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as native
from console_api import db
from console_api.builder_contracts import payload_digest


def make_flow(c, monkeypatch, version, policy):
    h = {
        "X-Console-User": "alice",
        "X-Console-Tenant": uuid4().hex,
        "X-Console-Role": "ADMIN",
        "X-AI-User-Token": "synthetic-native-projection",
    }
    sid = c.post("/builder/sessions", headers=h, json={"agent_id": "native-projection-target", "version": "1"}).json()["session"]["id"]
    tid, rid = uuid4().hex, "run_" + uuid4().hex
    user_request = "original-native-projection"
    binding = {
        "run_id": rid,
        "definition_digest": "a" * 64,
        "session_revision": 1,
        "baseline_digest": payload_digest(None),
        "agent_version": version,
        "planning_policy": policy,
        "planner_input_digest": payload_digest(BODY),
        **PINS,
    }
    if version == native.VERSION:
        binding.update(native.NATIVE_PINS)
    turn_input = {
        "request_id": user_request,
        "message": BODY["message"],
        "expected_revision": 0,
        "planning_mode": "managed-runtime-v1",
        "planner_input": BODY,
        "managed_run": binding,
    }

    async def seed():
        async with db.SessionLocal() as session:
            session.add(
                db.BuilderConversationTurn(
                    id=tid,
                    session_id=sid,
                    tenant_id=h["X-Console-Tenant"],
                    user_id="alice",
                    request_id=user_request,
                    input=deepcopy(turn_input),
                    input_digest=payload_digest(
                        {key: turn_input[key] for key in ["request_id", "message", "expected_revision", "planning_mode"]}
                    ),
                    state="planning",
                )
            )
            await session.commit()

    c.portal.call(seed)

    async def identity(token, op):
        if token != h["X-AI-User-Token"] or op.user != "alice" or op.tenant != h["X-Console-Tenant"]:
            raise HTTPException(403, "synthetic current human mismatch")

    monkeypatch.setattr(conversation, "current_identity", identity)
    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME", "1")
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "f" * 64)
    state = {"runtime": "working", "mutate": None, "result": None}
    controls = []

    def response():
        metadata = {
            "tenant_id": h["X-Console-Tenant"],
            "subject": "human:alice",
            "definition_digest": "a" * 64,
            "input_digest": payload_digest(BODY),
            "agent_version": version,
            "planning_policy": policy,
            **PINS,
        }
        if version == native.VERSION:
            metadata.update(native.NATIVE_PINS)
        value = {
            "run_id": rid,
            "session_id": sid,
            "turn_id": tid,
            "state": state["runtime"],
            "complete": state["runtime"] in {"completed", "failed", "canceled"},
            "metadata": metadata,
            "managed_run": {
                "run_id": rid,
                "agent_id": "platform-builder-synthetic",
                "version": version,
                "definition_digest": "a" * 64,
                "state": state["runtime"],
                "last_seq": 1,
            },
            "items": [
                {
                    "seq": 1,
                    "type": "run.created",
                    "call_id": None,
                    "tool_name": None,
                    "status": None,
                    "summary": "Owned synthetic Run metadata",
                    "event_payload_digest": "d" * 64,
                }
            ],
            "result": deepcopy(state["result"]),
        }
        if state["mutate"]:
            state["mutate"](value)
        return value

    def remote(req):
        packet = json.loads(req.content)
        assert set(packet) == {"protocol", "run_id", "session_id", "turn_id", "operator_role"}
        verify_packet(req.headers[HEADER], packet, tenant=h["X-Console-Tenant"], subject="human:alice", session_id=sid)
        assert req.headers["Authorization"] == "Bearer " + h["X-AI-User-Token"]
        assert packet["run_id"] == rid and packet["turn_id"] == tid
        kind = req.url.path.rsplit("/", 1)[-1]
        assert kind in {"inspect", "cancel"}
        controls.append(kind)
        if kind == "cancel":
            state["runtime"] = "canceled"
        return httpx.Response(200, json=response())

    monkeypatch.setattr(client, "_transport", httpx.MockTransport(remote))

    async def change(turn_state=None, altered_input=False):
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, tid)
            if turn_state:
                row.state = turn_state
            if altered_input:
                data = deepcopy(row.input)
                data["planner_input"]["message"] = "changed actual original input"
                row.input = data
            await session.commit()

    def stored():
        async def read():
            async with db.SessionLocal() as session:
                target = await session.get(db.BuilderSession, sid)
                row = await session.get(db.BuilderConversationTurn, tid)
                from sqlalchemy import func, select

                actions = await session.scalar(
                    select(func.count()).select_from(db.BuilderActionRecord).where(db.BuilderActionRecord.session_id == sid)
                )
                return {"turn_state": row.state, "turn_result": row.result, "pending": target.pending_action_id, "actions": actions}

        return c.portal.call(read)

    return {
        "c": c,
        "h": h,
        "sid": sid,
        "tid": tid,
        "rid": rid,
        "version": version,
        "policy": policy,
        "request_id": user_request,
        "state": state,
        "controls": controls,
        "change": change,
        "stored": stored,
    }


@pytest.fixture
def flow(c, monkeypatch):
    return make_flow(c, monkeypatch, native.VERSION, native.POLICY)


@pytest.fixture
def legacy_flow(c, monkeypatch):
    return make_flow(c, monkeypatch, "managed-builder-v13", "builder-managed-tool-decision-v21")


def test_process_projection_bound_current_original_native_and_legacy(flow):
    f = flow
    response = f["c"].get(f"/builder/sessions/{f['sid']}/conversation/by-request/{f['request_id']}/managed-events", headers=f["h"])
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["managed_run"]["version"] == f["version"] and value["managed_run"]["run_id"] == f["rid"]
    assert set(value["managed_run"]) == {"run_id", "agent_id", "version", "definition_digest", "state", "last_seq"}
    assert value["scope"]["tenant_id"] == f["h"]["X-Console-Tenant"] and value["next_seq"] == 1
    assert f["controls"] == ["inspect"] and f["stored"]()["actions"] == 0


@pytest.mark.parametrize(
    "where,key,missing",
    [
        ("metadata", "native_protocol", True),
        ("metadata", "native_compiler_digest", False),
        ("metadata", "planner_manifest_digest", False),
        ("metadata", "input_digest", False),
        ("metadata", "agent_version", False),
        ("managed_run", "version", False),
    ],
)
def test_native_process_refuses_missing_or_cross_bound_projection(flow, where, key, missing):
    f = flow

    def mutate(value):
        if missing:
            value[where].pop(key)
        else:
            value[where][key] = "0" * 64

    f["state"]["mutate"] = mutate
    r = f["c"].get(f"/builder/sessions/{f['sid']}/conversation/by-request/{f['request_id']}/managed-events", headers=f["h"])
    assert r.status_code == 503
    assert f["stored"]()["actions"] == 0


def test_native_process_cannot_bind_changed_actual_planner_body_to_old_digest(flow):
    f = flow
    f["c"].portal.call(f["change"], None, True)
    r = f["c"].get(f"/builder/sessions/{f['sid']}/conversation/by-request/{f['request_id']}/managed-events", headers=f["h"])
    assert r.status_code == 503


def native_completed(f):
    result = terminal()["result"]
    result["evidence"].update(tenant_id=f["h"]["X-Console-Tenant"], run_id=f["rid"])
    f["state"].update(runtime="completed", result=result)


def test_native_collect_creates_only_one_human_pending_proposal_without_new_run(flow):
    f = flow
    native_completed(f)
    url = f"/builder/sessions/{f['sid']}/conversation/{f['tid']}/collect"
    first = f["c"].post(url, headers=f["h"])
    assert first.status_code == 200, first.text
    assert first.json()["turn"]["result"]["draft"] == f["state"]["result"]["draft"]
    stored = f["stored"]()
    assert stored["turn_state"] == "completed" and stored["actions"] == 1 and stored["pending"]
    again = f["c"].post(url, headers=f["h"])
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert f["controls"] == ["inspect"] and f["stored"]()["actions"] == 1


@pytest.mark.parametrize("key", ["native_protocol", "native_template_sha256", "native_compiler_digest", "input_digest", "agent_version"])
def test_native_collect_bad_inspection_never_persists_a_proposal(flow, key):
    f = flow
    native_completed(f)

    def mutate(value):
        value["metadata"][key] = "0" * 64

    f["state"]["mutate"] = mutate
    response = f["c"].post(f"/builder/sessions/{f['sid']}/conversation/{f['tid']}/collect", headers=f["h"])
    assert response.status_code == 409 and f["stored"]()["pending"] is None and f["stored"]()["actions"] == 0


def test_stop_current_scope_contains_new_native_pins_without_expanding_legacy(flow):
    f = flow
    f["c"].portal.call(f["change"], "cancelled")
    url = f"/builder/sessions/{f['sid']}/conversation/{f['tid']}/stop-recovery"
    preview = f["c"].get(url, headers=f["h"])
    assert preview.status_code == 200, preview.text
    value = preview.json()
    present = set(value["scope"]) & set(native.NATIVE_PINS)
    assert present == (set(native.NATIVE_PINS) if f["version"] == native.VERSION else set())
    result = f["c"].post(
        url,
        headers=f["h"],
        json={"confirmed": True, "run_id": f["rid"], "definition_digest": "a" * 64, "basis_digest": value["basis_digest"]},
    )
    assert result.status_code == 200 and result.json()["runtime_state"] == "canceled"
    assert result.json()["inference_physically_stopped"] is False
    assert f["controls"] == ["inspect", "inspect", "cancel"] and f["stored"]()["actions"] == 0


@pytest.mark.parametrize("key", ["native_data_encoding", "native_compiler_digest", "input_digest", "agent_version"])
def test_stop_refuses_wrong_current_native_metadata_before_cancel(flow, key):
    f = flow
    f["c"].portal.call(f["change"], "cancelled")

    def mutate(value):
        value["metadata"][key] = "0" * 64

    f["state"]["mutate"] = mutate
    response = f["c"].get(f"/builder/sessions/{f['sid']}/conversation/{f['tid']}/stop-recovery", headers=f["h"])
    assert response.status_code == 503 and f["controls"] == ["inspect"]
    assert f["stored"]()["actions"] == 0


def test_legacy_projection_and_stop_remain_resource_only(legacy_flow):
    f = legacy_flow
    process = f["c"].get(f"/builder/sessions/{f['sid']}/conversation/by-request/{f['request_id']}/managed-events", headers=f["h"])
    assert process.status_code == 200 and process.json()["managed_run"]["version"] == "managed-builder-v13"
    f["c"].portal.call(f["change"], "cancelled")
    preview = f["c"].get(f"/builder/sessions/{f['sid']}/conversation/{f['tid']}/stop-recovery", headers=f["h"])
    assert preview.status_code == 200 and not (set(preview.json()["scope"]) & set(native.NATIVE_PINS))
    assert f["controls"] == ["inspect", "inspect"] and f["stored"]()["actions"] == 0


def test_legacy_collect_accepts_unchanged_old_proof(legacy_flow):
    from test_builder_managed_v13_callback_client import terminal as old_terminal

    f = legacy_flow
    result = old_terminal()[0]["result"]
    result["evidence"].update(tenant_id=f["h"]["X-Console-Tenant"], input_digest=payload_digest(BODY), run_id=f["rid"])
    f["state"].update(runtime="completed", result=result)
    receipt = f["c"].post(f"/builder/sessions/{f['sid']}/conversation/{f['tid']}/collect", headers=f["h"])
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["turn"]["result"]["decision"] == "refuse"
    assert f["stored"]()["actions"] == 0 and f["controls"] == ["inspect"]


@pytest.mark.parametrize("change", ["planner", "typed_binding", "cancel", "target"])
def test_final_inspect_window_cannot_return_stale_original_source(flow, monkeypatch, change):
    f = flow
    original = client.control

    async def moving(*args, **kwargs):
        value = await original(*args, **kwargs)
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, f["tid"])
            target = await session.get(db.BuilderSession, f["sid"])
            if change == "planner":
                data = deepcopy(turn.input)
                data["planner_input"]["message"] = "late change"
                turn.input = data
            elif change == "typed_binding":
                data = deepcopy(turn.input)
                # 1 == True in Python, but canonical JSON must distinguish them.
                data["managed_run"]["session_revision"] = True
                from sqlalchemy import update

                await session.execute(
                    update(db.BuilderConversationTurn).where(db.BuilderConversationTurn.id == f["tid"]).values(input=data)
                )
            elif change == "cancel":
                turn.state = "cancelled"
            else:
                target.version = "2"
            await session.commit()
        return value

    monkeypatch.setattr(client, "control", moving)
    response = f["c"].get(f"/builder/sessions/{f['sid']}/conversation/by-request/{f['request_id']}/managed-events", headers=f["h"])
    assert response.status_code == 503 and f["stored"]()["actions"] == 0


def test_last_owned_session_await_cannot_hide_concurrent_cancel(flow, monkeypatch):
    from console_api import builder_managed_process as process

    f = flow
    original, calls = process.sessions.owned_session, []

    async def changed(session, sid, op):
        value = await original(session, sid, op)
        calls.append(1)
        if len(calls) == 2:
            async with db.SessionLocal() as other:
                turn = await other.get(db.BuilderConversationTurn, f["tid"])
                turn.state = "cancelled"
                await other.commit()
        return value

    monkeypatch.setattr(process.sessions, "owned_session", changed)
    r = f["c"].get(f"/builder/sessions/{f['sid']}/conversation/by-request/{f['request_id']}/managed-events", headers=f["h"])
    assert r.status_code == 503
