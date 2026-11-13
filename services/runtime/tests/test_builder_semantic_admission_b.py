"""Signed admission/inspection boundaries; mocked driver, no native/model calls."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_auth import idp  # noqa: F401 - actual local signed JWT fixture

from ai_contract import builder_human_sources_v1 as sources
from ai_contract.builder_managed_transport import HEADER, sign_packet, verify_packet
from runtime.api import builder_semantic_managed_v1 as api
from runtime.execution import builder_semantic_managed_v1 as managed
from runtime.state import db


@pytest.fixture
def setup_admission(client, idp, monkeypatch):  # noqa: F811 - fixture
    tenant, sid, tid = uuid4().hex, uuid4().hex, uuid4().hex
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "00" * 32)
    monkeypatch.setenv("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION", "1")
    monkeypatch.setattr(managed, "provider_binding", lambda protocol="builder-semantic-extract-v5": {
        "base_url": "http://127.0.0.1:9/v1", "requested_model": "engineering-no-model",
        "expected_response_model": "engineering-no-model", "identity_kind": "mutable_remote_declaration",
        "max_output_tokens": 512, **({"tool_choice": {"type": "function", "function": {"name": "record_semantic_extraction_v9"}}}
        if protocol == "builder-semantic-extract-v9" else {})})
    scope = dict(tenant_id=tenant, user_id="alice", session_id=sid, agent_id="target", version="1",
                 session_revision=1, agent_revision=0, baseline_digest=sources.digest(None))
    turn = dict(turn_id=tid, request_id="engineering-admission", tenant_id=tenant, user_id="alice",
        session_id=sid, agent_id="target", version="1", session_revision=1, state="planning",
        message="Independent admission source only.", turn_input_digest="b" * 64, assistant_result=None)
    bundle = sources.build_bundle(scope, [turn], current_turn_id=tid, pending_action_id=None)
    binding = dict(protocol=managed.INPUT, phase="planning", session_id=sid, turn_id=tid,
        operator_role="ADMIN", bundle=bundle, baseline=None,
        context={k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version")},
        contract_digest=managed.semantic.contract_digest(), confirmation=None)
    packet = dict(protocol="builder-semantic-managed-start-v1", run_id="run_"+uuid4().hex[:24], binding=binding)
    drives = []
    async def no_native(rid, agent, principal, messages, phase):
        drives.append((rid, phase))
        try:
            async with db.SessionLocal() as s:
                row = await s.get(db.Run, rid)
                row.state = "completed"
                await s.commit()
        finally:
            api._jobs.pop(rid, None)
    monkeypatch.setattr(api, "drive", no_native)
    token = idp.token({"sub": "alice", "tenant": tenant})
    def headers(data, *, subject="human:alice", jwt=None):
        return {"Authorization": "Bearer " + (jwt or token), HEADER: sign_packet(data,
            tenant=tenant, subject=subject, session_id=sid)}
    async def count():
        async with db.SessionLocal() as s:
            return await s.scalar(select(func.count()).select_from(db.Run).where(db.Run.tenant_id == tenant))
    return SimpleNamespace(client=client, idp=idp, tenant=tenant, sid=sid, tid=tid, packet=packet,
        token=token, headers=headers, drives=drives, count=lambda: client.portal.call(count))


def start(env, packet=None, headers=None):
    data = packet if packet is not None else env.packet
    return env.client.post("/v1/builder/semantic-managed-runs", json=data,
                           headers=headers if headers is not None else env.headers(data))


def inspect_packet(env, rid=None):
    return {"protocol": "builder-semantic-managed-inspect-v1", "run_id": rid or env.packet["run_id"],
            "session_id": env.sid, "turn_id": env.tid}


def child_packet(env, parent_id=None):
    expected = {"tenant_id": env.tenant, "user_id": "alice", "session_id": env.sid, "turn_id": env.tid,
        "parent_run_id": parent_id or env.packet["run_id"], "action_id": "confirmed-action",
        "payload_digest": "b" * 64, "candidate_digest": "c" * 64, "agent_id": "target", "version": "1"}
    return {"protocol": "builder-semantic-managed-start-v1", "run_id": "run_" + uuid4().hex[:24],
        "binding": {**deepcopy(env.packet["binding"]), "phase": "confirmation", "confirmation": expected}}


def test_same_original_start_is_idempotent_and_inspect_is_read_only(setup_admission):
    env = setup_admission
    first = start(env)
    assert first.status_code == 200
    assert start(env).status_code == 200
    packet = inspect_packet(env)
    response = env.client.post("/v1/builder/semantic-managed-runs/inspect", json=packet, headers=env.headers(packet))
    assert response.status_code == 200 and response.json()["run_id"] == env.packet["run_id"]
    verify_packet(response.headers[HEADER], response.json(), tenant=env.tenant, subject="human:alice", session_id=env.sid)
    assert env.count() == 1 and env.drives == [(env.packet["run_id"], "planning")]


@pytest.mark.parametrize("mutation", ["jwt", "missing_proof", "proof", "duplicate", "role", "session", "body", "extra"])
def test_jwt_hmac_and_original_body_required_before_admission(setup_admission, mutation):
    env = setup_admission
    data = deepcopy(env.packet)
    h = env.headers(data)
    if mutation == "jwt":
        h["Authorization"] = "Bearer invalid-synthetic-token"
    elif mutation == "missing_proof":
        h.pop(HEADER)
    elif mutation == "proof":
        h[HEADER] = "invalid"
    elif mutation == "duplicate":
        h = list(h.items()) + [(HEADER, h[HEADER])]
    elif mutation == "role":
        data["binding"]["operator_role"] = "PLATFORM_ADMIN"
    elif mutation == "session":
        data["binding"]["session_id"] = uuid4().hex
    elif mutation == "body":
        data["binding"]["context"]["agent_id"] = "other"
    else:
        data["origin_verified"] = True
    response = start(env, data, h)
    assert response.status_code in {401, 403, 422} and not env.drives and env.count() == 0


def test_same_run_cannot_change_phase_even_with_new_valid_server_signature(setup_admission):
    env = setup_admission
    assert start(env).status_code == 200
    child = child_packet(env)
    child["run_id"] = env.packet["run_id"]
    assert start(env, child).status_code == 409
    assert env.count() == 1 and len(env.drives) == 1


def test_same_run_cannot_change_signed_role_after_admission(setup_admission):
    env = setup_admission
    assert start(env).status_code == 200
    changed = deepcopy(env.packet)
    changed["binding"]["operator_role"] = "TENANT_ADMIN"
    assert start(env, changed).status_code == 409 and len(env.drives) == 1


def test_child_admission_preserves_parent_and_exact_request_idempotency(setup_admission):
    env = setup_admission
    assert start(env).status_code == 200
    child = child_packet(env)
    response = start(env, child)
    assert response.status_code == 200 and response.json()["phase"] == "confirmation"
    assert start(env, child).status_code == 200
    assert env.count() == 2 and [x[1] for x in env.drives] == ["planning", "confirmation"]


@pytest.mark.parametrize("mutation", ["phase", "context", "working"])
def test_child_requires_original_completed_planning_parent(setup_admission, mutation):
    env = setup_admission
    assert start(env).status_code == 200
    child = child_packet(env)
    if mutation == "context":
        child["binding"]["context"]["extra"] = "changed"
    elif mutation == "phase":
        other_child = child_packet(env)
        assert start(env, other_child).status_code == 200
        child["binding"]["confirmation"]["parent_run_id"] = other_child["run_id"]
    else:
        async def mark():
            async with db.SessionLocal() as s:
                row = await s.get(db.Run, env.packet["run_id"])
                row.state = "working"
                await s.commit()
        env.client.portal.call(mark)
    response = start(env, child)
    assert response.status_code == 409
    assert all(rid != child["run_id"] for rid, _ in env.drives)


def test_inspect_wrong_session_or_human_cannot_read_original_private_result(setup_admission):
    env = setup_admission
    assert start(env).status_code == 200
    packet = inspect_packet(env)
    packet["turn_id"] = uuid4().hex
    response = env.client.post("/v1/builder/semantic-managed-runs/inspect", json=packet, headers=env.headers(packet))
    assert response.status_code == 404
    packet = inspect_packet(env)
    bob = env.idp.token({"sub": "bob", "tenant": env.tenant})
    response = env.client.post("/v1/builder/semantic-managed-runs/inspect", json=packet,
                              headers=env.headers(packet, subject="human:bob", jwt=bob))
    assert response.status_code == 404 and len(env.drives) == 1


def test_provider_read_is_authenticated_and_creates_no_run(setup_admission):
    env = setup_admission
    assert env.client.get("/v1/builder/semantic-managed-provider").status_code == 401
    response = env.client.get("/v1/builder/semantic-managed-provider", headers={"Authorization": "Bearer " + env.token})
    assert response.status_code == 200 and response.json()["creates_run"] is False
    assert response.json()["provider_request_sent"] is False and env.count() == 0 and not env.drives


@pytest.mark.parametrize("case", ["missing_parent", "foreign_existing_run", "foreign_owned_source", "foreign_parent"])
def test_unavailable_parent_or_foreign_run_is_a_controlled_denial(setup_admission, case):
    env = setup_admission
    if case == "missing_parent":
        child = child_packet(env, parent_id="run_" + uuid4().hex[:24])
        response = start(env, child)
    else:
        assert start(env).status_code == 200
        bob = env.idp.token({"sub": "bob", "tenant": env.tenant})
        data = child_packet(env) if case == "foreign_parent" else deepcopy(env.packet)
        if case in {"foreign_owned_source", "foreign_parent"}:
            bound = data["binding"]
            scope = {**bound["bundle"]["scope"], "user_id": "bob"}
            turns = [{**turn, "user_id": "bob"} for turn in bound["bundle"]["turns"]]
            bound["bundle"] = sources.build_bundle(scope, turns, current_turn_id=env.tid, pending_action_id=None)
            bound["context"]["user_id"] = "bob"
            if bound["confirmation"] is not None:
                bound["confirmation"]["user_id"] = "bob"
        response = start(env, data, headers=env.headers(data, subject="human:bob", jwt=bob))
    assert response.status_code in {403, 404, 409}


@pytest.mark.parametrize("protocol", ["builder-semantic-extract-v5", "builder-semantic-extract-v6",
                                     "builder-semantic-extract-v7",
                                     "builder-semantic-extract-v8",
                                     "builder-semantic-extract-v9", "unknown-semantic-profile"])
def test_readonly_provider_matches_explicit_protocol_or_fails_closed(setup_admission, monkeypatch, protocol):
    env = setup_admission
    monkeypatch.setenv("RUNTIME_BUILDER_SEMANTIC_PROTOCOL", protocol)
    response = env.client.get("/v1/builder/semantic-managed-provider", headers={"Authorization": "Bearer " + env.token})
    if protocol == "unknown-semantic-profile":
        assert response.status_code == 503
    else:
        selected = managed.semantic_of({"extract_protocol": protocol})
        assert response.status_code == 200
        value = response.json()
        assert value["semantic_protocol"] == protocol
        assert value["semantic_contract_digest"] == selected.contract_digest()
        assert value["agent_version"] == managed.version_for("planning", protocol)
        if protocol == "builder-semantic-extract-v9":
            assert value["provider_declaration"]["tool_choice"] == {
                "type": "function", "function": {"name": "record_semantic_extraction_v9"}}
        else:
            assert "tool_choice" not in value["provider_declaration"]
        assert value["provider_request_sent"] is False and value["read_only"] is True and value["creates_run"] is False
    assert env.count() == 0 and not env.drives
