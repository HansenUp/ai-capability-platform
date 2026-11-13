"""B0 shape/digest tests: no database dispatch or model-success assumptions."""
import math

import pytest
from pydantic import ValidationError

from console_api.builder_contracts import (
    ACTION_REGISTRY, BuilderAction, DraftPayload, canonical_json, parse_tool_call, payload_digest,
)


def call(**overrides):
    return {"action": "save_draft", "request_id": "req-1", "agent_id": "demo", "version": "v1",
            "expected_revision": 0, "arguments": {"config": {"extension": {"z": [1, None, False], "a": "中文"}}}, **overrides}


def test_save_preserves_extensions_and_canonical_order():
    item = parse_tool_call(call())
    assert item.arguments == call()["arguments"]
    assert payload_digest({"b": 1, "a": [False, None]}) == payload_digest({"a": [False, None], "b": 1})
    assert payload_digest(item.canonical_payload()) != payload_digest(parse_tool_call(call(expected_revision=1)).canonical_payload())


@pytest.mark.parametrize("revision", [None, True, "0", -1, 1.1])
def test_save_requires_strict_cas(revision):
    with pytest.raises(ValidationError):
        parse_tool_call(call(expected_revision=revision))


def test_save_missing_cas_rejected():
    value = call()
    del value["expected_revision"]
    with pytest.raises(ValidationError):
        parse_tool_call(value)


@pytest.mark.parametrize("override", [
    {"action": "delete"}, {"tenant_id": "other"}, {"user": "admin"},
    {"arguments": {"owner": "admin"}}, {"arguments": {"config": None}},
    {"arguments": {"model_alias": 123}}, {"arguments": {"config": {"execution_limits": {"max_concurrent_runs": True}}}},
])
def test_unknown_or_invalid_fields_fail_closed(override):
    with pytest.raises(ValidationError):
        parse_tool_call(call(**override))


@pytest.mark.parametrize("value", [math.nan, math.inf, {1: "bad"}, (1, 2), {"v": object()}])
def test_non_json_rejected(value):
    with pytest.raises((ValueError, TypeError)):
        canonical_json(value)


def test_digest_binds_target_action_request_and_arguments():
    base = payload_digest(parse_tool_call(call()).canonical_payload())
    for override in ({"agent_id": "other"}, {"version": "v2"}, {"action": "propose"},
                     {"request_id": "req-2"}, {"arguments": {"system_prompt": "changed"}}):
        assert payload_digest(parse_tool_call(call(**override)).canonical_payload()) != base


def test_registry_does_not_expose_dispatch_or_user_permission():
    assert set(ACTION_REGISTRY) == set(BuilderAction)
    assert all(not entry.dispatcher_available for entry in ACTION_REGISTRY.values())
    assert "ADMIN" in ACTION_REGISTRY[BuilderAction.SAVE_DRAFT].prerequisites
    assert ACTION_REGISTRY[BuilderAction.PUBLISH].stage == "B2"
    with pytest.raises(TypeError):
        ACTION_REGISTRY[BuilderAction.SAVE_DRAFT] = None


def test_read_and_publish_arguments_are_action_specific():
    parse_tool_call(call(action="read_draft", expected_revision=None, arguments={}))
    with pytest.raises(ValidationError):
        parse_tool_call(call(action="read_draft", arguments={"config": {}}))
    with pytest.raises(ValidationError):
        parse_tool_call(call(action="publish", arguments={"quality_report_ref": "quality:x", "expected_digest": "a" * 64, "canary_percent": True}))
    parse_tool_call(call(action="publish", arguments={"quality_report_ref": "quality:x", "expected_digest": "a" * 64, "canary_percent": 0}))


def test_payload_defaults_match_existing_draft_and_config_not_authorized():
    assert DraftPayload().model_dump() == {"system_prompt": "", "model_alias": "default-chat", "harness": None, "config": {}}
    # Shape acceptance is explicitly not a resource grant.
    assert DraftPayload(config={"resource_mounts": [{"id": "not-authorized"}]}).config["resource_mounts"]
