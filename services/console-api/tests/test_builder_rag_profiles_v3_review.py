"""Readonly V3 profile bridge witness: actual Console auth/DB, synthetic Runtime."""

import json

import httpx
import pytest
from test_builder_rag_profiles import payload, setup

from console_api import builder_rag_profiles as bridge

POLICY = "bounded-cited-chat-json-v3"


def install(c, monkeypatch, mutation=None):
    headers, sid, doc, reads = setup(c, monkeypatch)
    original = bridge._transport.handler

    def source(request):
        body = json.loads(request.content)
        if request.url.path == "/v1/builder/rag/profiles":
            assert body["generation_policy"] == POLICY
            reply = original(
                httpx.Request(
                    request.method, request.url, headers=request.headers, json={k: v for k, v in body.items() if k != "generation_policy"}
                )
            )
            value = reply.json()
            profile = value["profile"]
            profile["profile_id"] = "local-neural-generation-json-v3"
            profile["config"]["synthetic_rag"]["generation"]["policy"] = POLICY
            if mutation:
                mutation(profile)
            return httpx.Response(200, json=value)
        return original(request)

    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(source))
    return headers, sid, doc, reads


def test_explicit_v3_profile_forwarded_exact_and_does_not_save_or_create_run(c, monkeypatch):
    headers, sid, doc, reads = install(c, monkeypatch)
    before = c.get("/builder/sessions/" + sid, headers=headers).json()
    response = c.post(
        f"/builder/sessions/{sid}/rag-profiles", headers=headers, json=payload(doc, "neural_generation") | {"generation_policy": POLICY}
    )
    assert response.status_code == 200, response.text
    item = response.json()["profile"]
    assert item["profile_id"] == "local-neural-generation-json-v3"
    assert item["config"]["synthetic_rag"]["generation"]["policy"] == POLICY
    assert c.get("/builder/sessions/" + sid, headers=headers).json() == before
    assert c.get("/agents", headers=headers).json() == []
    assert reads == [("POST", "/v1/builder/rag/profiles"), ("POST", "/v1/rag/validate")]


@pytest.mark.parametrize("mutation", ["v2id", "v2policy", "null", "missing", "unknown"])
def test_v3_source_cannot_supply_crosspair_or_invalid_policy(c, monkeypatch, mutation):
    def change(profile):
        generation = profile["config"]["synthetic_rag"]["generation"]
        if mutation == "v2id":
            profile["profile_id"] = "local-neural-generation-json-v2"
        elif mutation == "missing":
            generation.pop("policy")
        else:
            generation["policy"] = {"v2policy": "bounded-cited-chat-json-v2", "null": None, "unknown": "unknown"}[mutation]

    headers, sid, doc, _ = install(c, monkeypatch, change)
    response = c.post(
        f"/builder/sessions/{sid}/rag-profiles", headers=headers, json=payload(doc, "neural_generation") | {"generation_policy": POLICY}
    )
    assert response.status_code == 502 and "profile" not in response.json()
