"""Actual Console ownership and HTTP contract, controlled Runtime; no model."""
import json

import httpx
import pytest
from test_builder_rag_profiles import payload
from test_builder_rag_profiles_v4_review import install

from console_api import builder_rag_profiles as bridge


def source(c, monkeypatch, mutation=None):
    headers, sid, doc, reads = install(c, monkeypatch)
    previous = bridge._transport.handler
    forwarded = []

    def handler(request):
        if request.url.path != "/v1/builder/rag/profiles":
            return previous(request)
        body = json.loads(request.content)
        forwarded.append(body)
        assert body["evaluation_policy"] in {"cited-claims-nli-v2", "cited-scoped-atomic-nli-v1", "typed-record-canonical-nli-v1"}
        response = previous(httpx.Request(request.method, request.url, headers=request.headers,
                                         json={k: v for k, v in body.items() if k not in {"evaluation_policy", "evaluation_revision"}}))
        value = response.json()
        profile = value["profile"]
        profile["profile_id"] += {"cited-claims-nli-v2": "-quality-v2", "cited-scoped-atomic-nli-v1": "-quality-record-v1",
                                  "typed-record-canonical-nli-v1": "-quality-typed-v1"}[body["evaluation_policy"]]
        profile["config"]["synthetic_rag"]["generation"]["evaluation"]["policy_version"] = body["evaluation_policy"]
        if "evaluation_revision" in body:
            assert body["evaluation_revision"] == 2
            profile["profile_id"] += "-r2"
            profile["config"]["synthetic_rag"]["generation"]["evaluation"]["policy_revision"] = 2
        if mutation:
            mutation(profile)
        return httpx.Response(200, json=value)

    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(handler))
    return headers, sid, doc, reads, forwarded


def selection(doc):
    return payload(doc, "neural_generation") | {
        "generation_policy": "bounded-cited-chat-json-14b-v4", "evaluation_policy": "cited-claims-nli-v2"}


@pytest.mark.parametrize("policy,revision", [("cited-claims-nli-v2", None), ("cited-claims-nli-v2", 2),
                                            ("cited-scoped-atomic-nli-v1", None), ("typed-record-canonical-nli-v1", None)])
def test_explicit_new_quality_policy_is_readonly_and_exactly_bound(c, monkeypatch, policy, revision):
    h, sid, doc, _, forwarded = source(c, monkeypatch)
    before = c.get("/builder/sessions/" + sid, headers=h).json()
    body = selection(doc) | {"evaluation_policy": policy} | ({"evaluation_revision": revision} if revision else {})
    response = c.post(f"/builder/sessions/{sid}/rag-profiles", headers=h, json=body)
    assert response.status_code == 200, response.text
    profile = response.json()["profile"]
    suffix = {"cited-claims-nli-v2": "-quality-v2", "cited-scoped-atomic-nli-v1": "-quality-record-v1",
              "typed-record-canonical-nli-v1": "-quality-typed-v1"}[policy]
    assert profile["profile_id"] == "local-neural-generation-14b-json-v4" + suffix + ("-r2" if revision else "")
    assert profile["config"]["synthetic_rag"]["generation"]["evaluation"]["policy_version"] == policy
    assert forwarded == [body]
    assert c.get("/builder/sessions/" + sid, headers=h).json() == before
    assert c.get("/agents", headers=h).json() == []


@pytest.mark.parametrize("bad", [None, 2.0, True, 3])
def test_explicit_revision_must_be_integer2_before_source_read(c, monkeypatch, bad):
    h, sid, doc, reads, forwarded = source(c, monkeypatch)
    response = c.post(f"/builder/sessions/{sid}/rag-profiles", headers=h,
                      json=selection(doc) | {"evaluation_revision": bad})
    assert response.status_code == 422 and reads == forwarded == []


@pytest.mark.parametrize("bad", [None, "cited-claims-nli-v1", "unknown", False])
def test_invalid_or_implicit_quality_selection_does_not_read_source(c, monkeypatch, bad):
    h, sid, doc, reads, forwarded = source(c, monkeypatch)
    response = c.post(f"/builder/sessions/{sid}/rag-profiles", headers=h, json=selection(doc) | {"evaluation_policy": bad})
    assert response.status_code == 422 and reads == forwarded == []


@pytest.mark.parametrize("mutation", ["policy", "profile"])
def test_new_selection_rejects_old_source_reply(c, monkeypatch, mutation):
    def change(profile):
        if mutation == "policy":
            profile["config"]["synthetic_rag"]["generation"]["evaluation"]["policy_version"] = "cited-claims-nli-v1"
        else:
            profile["profile_id"] = "local-neural-generation-14b-json-v4"
    h, sid, doc, _, _ = source(c, monkeypatch, change)
    response = c.post(f"/builder/sessions/{sid}/rag-profiles", headers=h, json=selection(doc))
    assert response.status_code == 502 and "profile" not in response.json()
