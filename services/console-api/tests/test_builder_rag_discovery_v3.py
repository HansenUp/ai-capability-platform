"""Future V10 four-generation bridge; no registration, model or business write."""

from copy import deepcopy

import pytest
from fastapi import HTTPException
from test_builder_rag_discovery_v2 import context, digest

from console_api import builder_rag_discovery_v3 as wrapper


def observed(generation, mode="neural_generation"):
    value = context("structured_v3" if generation == "structured_14b_v4" else generation, mode)
    if generation == "structured_14b_v4" and mode == "neural_generation":
        p = value["items"][0]["profile"]
        p["profile_id"] = wrapper.PROFILE_ID_V4
        p["config"]["synthetic_rag"]["generation"].update(policy=wrapper.POLICY_V4, model_digest=wrapper.MODEL_V4)
        value["items"][0]["profile_ref"] = digest(p)
        value["context_digest"] = digest({k: v for k, v in value.items() if k != "context_digest"})
    return value


@pytest.mark.parametrize("generation", ["legacy", "structured_v2", "structured_v3", "structured_14b_v4"])
@pytest.mark.parametrize("mode", ["keyword", "neural_generation"])
def test_four_explicit_selectors_preserve_actual_profile(generation, mode):
    value = observed(generation, mode)
    before = deepcopy(value)
    result = wrapper.wrap_observation(value, generation=generation)
    assert result == {"protocol": "managed-builder-rag-discovery-v2", "generation": generation, "context": value}
    assert value == before


@pytest.mark.parametrize(
    "requested,supplied", [("structured_14b_v4", "structured_v3"), ("structured_v3", "structured_14b_v4"), ("structured_14b_v4", "legacy")]
)
def test_never_silent_generation_upgrade_or_downgrade(requested, supplied):
    with pytest.raises(HTTPException):
        wrapper.wrap_observation(observed(supplied), generation=requested)


@pytest.mark.parametrize("key,value", [("policy", "bounded-cited-chat-json-v3"), ("model_digest", "f" * 64)])
def test_new_id_does_not_launder_wrong_policy_or_model(key, value):
    ctx = observed("structured_14b_v4")
    p = ctx["items"][0]["profile"]
    p["config"]["synthetic_rag"]["generation"][key] = value
    ctx["items"][0]["profile_ref"] = digest(p)
    ctx["context_digest"] = digest({k: v for k, v in ctx.items() if k != "context_digest"})
    with pytest.raises(HTTPException):
        wrapper.wrap_observation(ctx, generation="structured_14b_v4")
