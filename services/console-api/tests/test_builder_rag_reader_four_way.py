"""Actual owned Console reader with mocked Runtime response; no external HTTP/model."""

from copy import deepcopy
from functools import partial

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request
from test_builder_rag_candidates import rehash
from test_builder_rag_candidates import setup as original_setup

from console_api import builder_rag_candidates_v3 as reader
from console_api import builder_rag_discovery_v3 as wrapper
from console_api.auth import Operator, Role


@pytest.mark.parametrize("generation", ["legacy", "structured_v2", "structured_v3", "structured_14b_v4"])
def test_four_actual_request_selectors_forward_and_produce_bound_observation(c, monkeypatch, generation):
    headers, sid, _, _, source = original_setup(c, monkeypatch)
    op = Operator("alice", headers["X-Console-Tenant"], Role.ADMIN)
    value = deepcopy(source)
    if generation != "legacy":
        profile = next(i["profile"] for i in value["items"] if i["profile"]["mode"] == "neural_generation")
        suffix = "v3" if generation == "structured_v3" else "v2"
        profile["profile_id"] = "local-neural-generation-json-" + suffix
        profile["config"]["synthetic_rag"]["generation"]["policy"] = "bounded-cited-chat-json-" + suffix
        if generation == "structured_14b_v4":
            profile["profile_id"] = wrapper.PROFILE_ID_V4
            profile["config"]["synthetic_rag"]["generation"].update(policy=wrapper.POLICY_V4, model_digest=wrapper.MODEL_V4)
        rehash(value)
    calls = []

    def source_request(request):
        calls.append(request)
        assert request.method == "GET" and not request.content
        assert request.url.path == "/v1/builder/rag/candidate-profiles-v3"
        assert dict(request.url.params) == {"generation": generation, "query": "public-exhibit.txt"}
        assert request.headers["authorization"] == "Bearer synthetic-current-user"
        return httpx.Response(200, json=value)

    monkeypatch.setattr(reader, "_transport", httpx.MockTransport(source_request))
    monkeypatch.setattr(reader, "_identity", reader.profiles._identity)
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "query_string": b"",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        }
    )
    before = c.get("/builder/sessions/" + sid, headers=headers).json()
    result = c.portal.call(partial(reader.build_candidates, sid, request, op, generation=generation, query="public-exhibit.txt"))
    observation = reader.planning_observation(
        result, sid=sid, agent=before["session"]["agent_id"], version="1", op=op, generation=generation
    )
    assert observation["generation"] == generation and observation["protocol"] == wrapper.PROTOCOL
    assert len(observation["context"]["items"]) == 2 and len(calls) == 1
    assert c.get("/builder/sessions/" + sid, headers=headers).json() == before


@pytest.mark.parametrize(
    "requested,supplied", [("structured_v3", "structured_v2"), ("structured_v2", "structured_v3"), ("structured_14b_v4", "structured_v3")]
)
def test_reader_rejects_response_from_other_generation_without_relabel(c, monkeypatch, requested, supplied):
    headers, sid, _, _, source = original_setup(c, monkeypatch)
    op = Operator("alice", headers["X-Console-Tenant"], Role.ADMIN)
    value = deepcopy(source)
    profile = next(i["profile"] for i in value["items"] if i["profile"]["mode"] == "neural_generation")
    suffix = "v3" if supplied == "structured_v3" else "v2"
    profile["profile_id"] = "local-neural-generation-json-" + suffix
    profile["config"]["synthetic_rag"]["generation"]["policy"] = "bounded-cited-chat-json-" + suffix
    rehash(value)
    monkeypatch.setattr(reader, "_transport", httpx.MockTransport(lambda _: httpx.Response(200, json=value)))
    monkeypatch.setattr(reader, "_identity", reader.profiles._identity)
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "query_string": b"",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        }
    )
    with pytest.raises(HTTPException) as exc:
        c.portal.call(partial(reader.build_candidates, sid, request, op, generation=requested, query="public-exhibit.txt"))
    assert exc.value.status_code == 502
