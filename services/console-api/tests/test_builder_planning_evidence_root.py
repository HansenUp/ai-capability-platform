"""Authenticated private planning reads; controlled Runtime, no native model."""
import json
from copy import deepcopy

import httpx
import pytest
import test_builder_semantic_v5_service_integration as upstream
from fastapi import HTTPException

from ai_contract import builder_human_sources_v1 as sources
from ai_contract.builder_managed_transport import HEADER, sign_packet, verify_packet
from console_api import builder_semantic_runtime_v5 as bridge

setup = upstream.setup
integrated = upstream.integrated


@pytest.fixture
def evidence_case(integrated, monkeypatch):
    c, headers, op, sid, observed = integrated
    wire = {
        "protocol": "builder-semantic-extract-v9", "operation": "create", "decision": "clarify",
        "question": "请提供人设。", "clarification_reason": "missing_field", "resource_ref": None, "edits": {},
    }
    monkeypatch.setattr(upstream, "wire_for", lambda packet: wire)
    turn = upstream.plan(integrated, "Public software inspection; persona not supplied.", 0)
    original = observed[0]
    runtime = {
        "protocol": "builder-semantic-managed-result-v1", "run_id": original["run_id"],
        "agent_version": "semantic-builder-v9-planning", "phase": "planning", "session_id": sid,
        "turn_id": turn["id"], "tenant_id": op.tenant, "subject": "human:" + op.user,
        "input_digest": sources.digest(original["binding"]), "state": "failed", "result": None,
        "model_evidence": [{"seq": 4, "type": "run.error", "payload": {"code": "SYNTHETIC_ERROR"}}],
        "creates_run": True, "authorizes_actions": False,
    }
    control = {"mutation": None, "bad_proof": False, "calls": []}

    def handler(request):
        packet = json.loads(request.content)
        assert request.method == "POST" and request.url.path == "/v1/builder/semantic-managed-runs/inspect"
        assert packet == {
            "protocol": "builder-semantic-managed-inspect-v1", "run_id": original["run_id"],
            "session_id": sid, "turn_id": turn["id"],
        }
        verify_packet(request.headers[HEADER], packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
        control["calls"].append(packet)
        value = deepcopy(runtime)
        if control["mutation"]:
            value.update(control["mutation"])
        proof = "invalid-proof" if control["bad_proof"] else sign_packet(
            value, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
        return httpx.Response(200, json=value, headers={HEADER: proof})

    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(handler))
    return c, headers, op, sid, turn, original, runtime, control


@pytest.mark.parametrize("integrated", ["v9"], indirect=True)
def test_owned_evidence_uses_signed_inspect_without_admission(evidence_case):
    c, headers, _, sid, turn, original, runtime, control = evidence_case
    response = c.get(f'/builder/semantic/sessions/{sid}/turns/{turn["id"]}/runtime-evidence', headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["runtime"] == runtime and body["run_id"] == original["run_id"]
    assert body["original_binding_canonical"] == sources.canonical(original["binding"])
    assert sources.digest(original["binding"]) == runtime["input_digest"]
    assert body["read_only"] is True and body["creates_run"] is body["authorizes_actions"] is False
    assert len(control["calls"]) == 1 and response.headers["cache-control"] == "no-store"
    detail = c.get("/builder/sessions/" + sid, headers=headers).json()
    assert detail["baseline"] is None and detail["actions"] == []


@pytest.mark.parametrize("integrated", ["v9"], indirect=True)
@pytest.mark.parametrize("mutation", [
    {"run_id": "run_" + "f" * 24}, {"subject": "human:bob"}, {"input_digest": "f" * 64},
    {"phase": "confirmation"}, {"authorizes_actions": True}, {"creates_run": False},
    {"agent_version": "semantic-builder-v8-planning"},
])
def test_signed_but_rebound_response_is_rejected(evidence_case, mutation):
    c, headers, _, sid, turn, _, _, control = evidence_case
    control["mutation"] = mutation
    response = c.get(f'/builder/semantic/sessions/{sid}/turns/{turn["id"]}/runtime-evidence', headers=headers)
    assert response.status_code == 502 and len(control["calls"]) == 1
    assert "runtime" not in response.json()


@pytest.mark.parametrize("integrated", ["v9"], indirect=True)
def test_unsigned_result_or_scope_query_is_not_evidence(evidence_case):
    c, headers, _, sid, turn, _, _, control = evidence_case
    path = f'/builder/semantic/sessions/{sid}/turns/{turn["id"]}/runtime-evidence'
    assert c.get(path + "?run_id=other", headers=headers).status_code == 422
    assert control["calls"] == []
    control["bad_proof"] = True
    assert c.get(path, headers=headers).status_code == 502


@pytest.mark.parametrize("integrated", ["v9"], indirect=True)
def test_current_identity_rechecked_after_rpc(evidence_case, monkeypatch):
    c, headers, _, sid, turn, _, _, control = evidence_case
    identities = []

    async def identity(token, op):
        identities.append(1)
        if len(identities) > 1:
            raise HTTPException(403, "Synthetic revocation during inspect")

    monkeypatch.setattr(bridge, "_identity", identity)
    response = c.get(f'/builder/semantic/sessions/{sid}/turns/{turn["id"]}/runtime-evidence', headers=headers)
    assert response.status_code == 403 and len(control["calls"]) == 1 and len(identities) == 2
    assert "runtime" not in response.json()


@pytest.mark.parametrize("integrated", ["v9"], indirect=True)
def test_typed_source_drift_during_read_is_rejected(evidence_case, monkeypatch):
    c, headers, _, sid, turn, _, _, control = evidence_case
    original_reader = bridge.planning_evidence_packet
    reads = []

    async def changed_packet(*args):
        packet, target = await original_reader(*args)
        packet = deepcopy(packet)
        # Python equality treats 0 and False as equal; the signed JSON does not.
        packet["synthetic_race_witness"] = False if reads else 0
        reads.append(1)
        return packet, target

    monkeypatch.setattr(bridge, "planning_evidence_packet", changed_packet)
    response = c.get(f'/builder/semantic/sessions/{sid}/turns/{turn["id"]}/runtime-evidence', headers=headers)
    assert response.status_code == 409 and len(control["calls"]) == 1
    assert len(reads) == 2 and "runtime" not in response.json()
