import json
from copy import deepcopy

import pytest

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_placement_v1 as placement
from console_api.builder_semantic_preview_v1 import PreviewError, build_preview


def case(config=None):
    config = config if config is not None else {"data_class": "public", "tools": [], "local_generation": {
        "policy": "locked-local-chat-v1", "model_digest": "b" * 64}, "x_public": {"a": False}}
    raw = json.dumps(config)
    scope = dict(tenant_id="synthetic", user_id="alice", session_id="s", agent_id="new", version="1",
                 session_revision=1, agent_revision=0, baseline_digest=sources.digest(None))
    text = "Persona exact. local-qwen mock " + raw
    turn = dict(turn_id="human", request_id="req", **{k: scope[k] for k in (
        "tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
        state="planning", message=text, turn_input_digest="a" * 64, assistant_result=None)
    bundle = sources.build_bundle(scope, [turn], current_turn_id="human", pending_action_id=None)
    def claim(field, quote, value, kind="literal", pointer=None):
        return dict(field=field, kind=kind, turn_id="human", quote=quote, pointer=pointer, value=value, role="instruction")
    payload = {"protocol": placement.PROTOCOL, "fields": [claim("system_prompt", "Persona exact", "Persona exact"),
        claim("model_alias", "local-qwen", "local-qwen"), claim("harness", "mock", "mock"),
        claim("config", raw, config, "json", "")], "config_assignments": []}
    profile = dict(profile_id="local-standalone-generation-v1", model_alias="local-qwen", harness="mock",
        config={"data_class": "public", "tools": [], "local_generation": {
            "policy": "locked-local-chat-v1", "model_digest": "b" * 64}},
        model_id="locked-local-model", revision="c" * 40, manifest_digest="b" * 64)
    caps = dict(protocol="builder-planning-context-v1", complete=False, selection_is_authorization=False,
                models={"status": "verified_matches", "items": [profile]})
    caps["context_digest"] = sources.digest(caps)
    context = dict(protocol="builder-planning-context-response-v1", **{k: scope[k] for k in (
        "tenant_id", "user_id", "session_id", "agent_id", "version")}, baseline_revision=0,
        baseline_digest=sources.digest(None), capabilities=caps, complete=False)
    return bundle, payload, context


def test_complete_original_full_four_remains_unsaveable():
    bundle, payload, context = case()
    before = deepcopy((bundle, payload, context))
    result = build_preview(bundle, payload, current_context=context, baseline=None)
    assert (bundle, payload, context) == before
    assert result["resource_compatible"] is True
    assert result["candidate_preview"]["config"]["x_public"] == {"a": False}
    assert result["next_step"] == "explicit_human_intent_confirmation"
    for key in ("saveable", "confirmable", "authorizes_actions", "human_intent_confirmed", "semantic_truth_verified"):
        assert result[key] is False
    assert result["source_bundle"] == bundle


def test_missing_template_clarifies_without_injection():
    bundle, payload, context = case({"x_public": {"a": False}})
    result = build_preview(bundle, payload, current_context=context, baseline=None)
    assert result["resource_compatible"] is False
    assert result["next_step"] == "clarify"
    assert result["candidate_preview"]["config"] == {"x_public": {"a": False}}


@pytest.mark.parametrize("key,value", [("tenant_id", "foreign"), ("user_id", "bob"),
    ("session_id", "other"), ("baseline_revision", 1), ("baseline_digest", "d" * 64)])
def test_current_scope_or_revision_changed_rejects(key, value):
    bundle, payload, context = case()
    context[key] = value
    with pytest.raises(PreviewError):
        build_preview(bundle, payload, current_context=context, baseline=None)


def test_context_mutation_without_rehash_rejected():
    bundle, payload, context = case()
    context["capabilities"]["models"]["items"][0]["config"]["tools"] = ["ticket.search"]
    with pytest.raises(PreviewError):
        build_preview(bundle, payload, current_context=context, baseline=None)


def test_unverified_role_cannot_be_confirmed_by_catalog():
    bundle, payload, context = case()
    payload["fields"][0]["role"] = "data"
    result = build_preview(bundle, payload, current_context=context, baseline=None)
    assert result["candidate_preview"] is None
    assert result["next_step"] == "clarify"
    assert result["human_intent_confirmed"] is False


def test_original_typed_value_change_rejected():
    bundle, payload, context = case()
    payload["fields"][3]["value"]["x_public"]["a"] = 0
    with pytest.raises(ValueError):
        build_preview(bundle, payload, current_context=context, baseline=None)
