"""Readonly V4 profile bridge witness: actual Console auth/DB, synthetic Runtime."""

import json

import httpx
import pytest
from test_builder_rag_profiles import payload, setup

from console_api import builder_rag_profiles as bridge

POLICY = "bounded-cited-chat-json-14b-v4"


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
            profile["profile_id"] = "local-neural-generation-14b-json-v4"
            profile["config"]["synthetic_rag"]["generation"]["policy"] = POLICY
            profile["config"]["synthetic_rag"]["generation"]["model_digest"] = (
                "7431da2cfb5c92e288a2193b52e90cdd9443eb363b7aee8cf719bd6a2c9bd676"
            )
            if mutation:
                mutation(profile)
            return httpx.Response(200, json=value)
        return original(request)

    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(source))
    return headers, sid, doc, reads


def test_explicit_v4_profile_forwarded_exact_and_does_not_save_or_create_run(c, monkeypatch):
    headers, sid, doc, reads = install(c, monkeypatch)
    before = c.get("/builder/sessions/" + sid, headers=headers).json()
    response = c.post(
        f"/builder/sessions/{sid}/rag-profiles", headers=headers, json=payload(doc, "neural_generation") | {"generation_policy": POLICY}
    )
    assert response.status_code == 200, response.text
    item = response.json()["profile"]
    assert item["profile_id"] == "local-neural-generation-14b-json-v4"
    assert item["config"]["synthetic_rag"]["generation"]["policy"] == POLICY
    assert c.get("/builder/sessions/" + sid, headers=headers).json() == before
    assert c.get("/agents", headers=headers).json() == []
    assert reads == [("POST", "/v1/builder/rag/profiles"), ("POST", "/v1/rag/validate")]


@pytest.mark.parametrize("mutation", ["v2id", "v3id", "v2policy", "v3policy", "null", "missing", "unknown"])
def test_v4_source_cannot_supply_crosspair_or_invalid_policy(c, monkeypatch, mutation):
    def change(profile):
        generation = profile["config"]["synthetic_rag"]["generation"]
        if mutation == "v2id":
            profile["profile_id"] = "local-neural-generation-json-v2"
        elif mutation == "v3id":
            profile["profile_id"] = "local-neural-generation-json-v3"
        elif mutation == "missing":
            generation.pop("policy")
        else:
            generation["policy"] = {
                "v2policy": "bounded-cited-chat-json-v2",
                "v3policy": "bounded-cited-chat-json-v3",
                "null": None,
                "unknown": "unknown",
            }[mutation]

    headers, sid, doc, _ = install(c, monkeypatch, change)
    response = c.post(
        f"/builder/sessions/{sid}/rag-profiles", headers=headers, json=payload(doc, "neural_generation") | {"generation_policy": POLICY}
    )
    assert response.status_code == 502 and "profile" not in response.json()


@pytest.mark.parametrize("who", ["human", "tenant", "role", "token"])
def test_v4_current_identity_and_owned_session_deny_before_source_read(c, monkeypatch, who):
    headers, sid, doc, reads = install(c, monkeypatch)
    if who == "human":
        headers.update({"X-Console-User": "bob", "X-AI-User-Token": "token-bob-" + headers["X-Console-Tenant"]})
    elif who == "tenant":
        headers.update({"X-Console-Tenant": "foreign", "X-AI-User-Token": "token-alice-foreign"})
    elif who == "role":
        headers["X-Console-Role"] = "USER"
    else:
        headers["X-AI-User-Token"] = "wrong"
    response = c.post(
        f"/builder/sessions/{sid}/rag-profiles", headers=headers, json=payload(doc, "neural_generation") | {"generation_policy": POLICY}
    )
    assert response.status_code in [403, 404] and "profile" not in response.json() and reads == []


def test_v4_late_identity_revocation_does_not_return_profile(c, monkeypatch):
    from fastapi import HTTPException

    headers, sid, doc, reads = install(c, monkeypatch)
    original = bridge._identity
    count = 0

    async def identity(token, op):
        nonlocal count
        count += 1
        if count > 1:
            raise HTTPException(403, "synthetic currenthuman revoked")
        return await original(token, op)

    monkeypatch.setattr(bridge, "_identity", identity)
    response = c.post(
        f"/builder/sessions/{sid}/rag-profiles", headers=headers, json=payload(doc, "neural_generation") | {"generation_policy": POLICY}
    )
    assert response.status_code == 403 and "profile" not in response.json()
    assert reads == [("POST", "/v1/builder/rag/profiles"), ("POST", "/v1/rag/validate")]
