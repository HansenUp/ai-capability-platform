"""Explicit v2 session profile bridge; real Console auth/DB, mock Runtime only."""

import json

import httpx
import pytest
from fastapi import HTTPException
from test_builder_rag_profiles import payload, setup

from console_api import builder_rag_profiles as bridge

POLICY = "bounded-cited-chat-json-v2"


def v2_setup(c, monkeypatch, mutation=None):
    h, sid, doc, reads = setup(c, monkeypatch)
    original = bridge._transport.handler
    forwarded = []

    def source(request):
        body = json.loads(request.content)
        forwarded.append(body)
        assert body.get("generation_policy") == POLICY
        legacy = {key: value for key, value in body.items() if key != "generation_policy"}
        reply = original(httpx.Request(request.method, request.url, headers=request.headers, json=legacy))
        value = reply.json()
        value["profile"]["profile_id"] = "local-neural-generation-json-v2"
        value["profile"]["config"]["synthetic_rag"]["generation"]["policy"] = POLICY
        if mutation:
            mutation(value)
        return httpx.Response(200, json=value)

    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(source))
    return h, sid, doc, reads, forwarded


def test_v2_exact_policy_forwarded_and_current_validation_unchanged_target(c, monkeypatch):
    h, sid, doc, reads, sent = v2_setup(c, monkeypatch)
    before = c.get("/builder/sessions/" + sid, headers=h).json()
    response = c.post(
        f"/builder/sessions/{sid}/rag-profiles", headers=h, json=payload(doc, "neural_generation") | {"generation_policy": POLICY}
    )
    assert response.status_code == 200, response.text
    profile = response.json()["profile"]
    assert profile["profile_id"] == "local-neural-generation-json-v2"
    assert profile["config"]["synthetic_rag"]["generation"]["policy"] == POLICY
    assert profile["config"]["synthetic_rag"]["generation"]["evaluation"]["policy_version"] == "cited-claims-nli-v1"
    assert sent[0]["generation_policy"] == POLICY
    assert "content" not in profile["document"] and "path" not in profile["document"]
    assert c.get("/builder/sessions/" + sid, headers=h).json() == before
    assert c.get("/agents", headers=h).json() == []
    assert reads == [("POST", "/v1/builder/rag/profiles"), ("POST", "/v1/rag/validate")]


@pytest.mark.parametrize("mutation", ["downgrade", "unknown", "missing", "wrong_id", "extra_generation", "extra_profile"])
def test_v2_source_cannot_downgrade_or_supply_arbitrary_generation(c, monkeypatch, mutation):
    def change(v):
        g = v["profile"]["config"]["synthetic_rag"]["generation"]
        if mutation == "downgrade":
            g.pop("policy")
            v["profile"]["profile_id"] = "local-neural-generation-v1"
        if mutation == "unknown":
            g["policy"] = "unknown"
        if mutation == "missing":
            del g["policy"]
        if mutation == "wrong_id":
            v["profile"]["profile_id"] = "local-neural-generation-v1"
        if mutation == "extra_generation":
            g["fallback"] = "keyword"
        if mutation == "extra_profile":
            v["profile"]["hidden_prompt"] = "untrusted"

    h, sid, doc, reads, _ = v2_setup(c, monkeypatch, change)
    response = c.post(
        f"/builder/sessions/{sid}/rag-profiles", headers=h, json=payload(doc, "neural_generation") | {"generation_policy": POLICY}
    )
    assert response.status_code == 502
    assert len(reads) == 1  # reject before authoritative validation, never fallback


@pytest.mark.parametrize(
    "mode,policy", [("keyword", POLICY), ("neural_generation", None), ("neural_generation", "unknown"), ("neural_generation", False)]
)
def test_invalid_opt_in_rejected_before_runtime(c, monkeypatch, mode, policy):
    h, sid, doc, reads = setup(c, monkeypatch)
    response = c.post(f"/builder/sessions/{sid}/rag-profiles", headers=h, json=payload(doc, mode) | {"generation_policy": policy})
    assert response.status_code == 422 and reads == []


def test_current_identity_rechecked_after_v2_verification(c, monkeypatch):
    h, sid, doc, _, _ = v2_setup(c, monkeypatch)
    original = bridge._identity
    calls = []

    async def identity(token, op):
        calls.append(True)
        if len(calls) == 3:
            raise HTTPException(403, "current human revoked")
        await original(token, op)

    monkeypatch.setattr(bridge, "_identity", identity)
    monkeypatch.setattr(bridge.rag_mounts, "_identity", identity)
    response = c.post(
        f"/builder/sessions/{sid}/rag-profiles", headers=h, json=payload(doc, "neural_generation") | {"generation_policy": POLICY}
    )
    assert response.status_code == 403 and len(calls) == 3


def test_legacy_request_rejects_unrequested_upgrade(c, monkeypatch):
    def upgrade(value):
        if "profile" in value:
            value["profile"]["profile_id"] = "local-neural-generation-json-v2"
            value["profile"]["config"]["synthetic_rag"]["generation"]["policy"] = POLICY

    h, sid, doc, reads = setup(c, monkeypatch, mutation=upgrade)
    response = c.post(f"/builder/sessions/{sid}/rag-profiles", headers=h, json=payload(doc, "neural_generation"))
    assert response.status_code == 502 and len(reads) == 1
