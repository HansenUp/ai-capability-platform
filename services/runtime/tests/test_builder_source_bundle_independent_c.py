"""Independent public whole-bundle/admission invariants, no services or inference."""

import json
from copy import deepcopy

import pytest

from ai_contract import builder_human_sources_v1 as sources
from runtime.api.builder_managed_runs import Binding
from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_definition as definition


def original():
    message = '系统提示词逐字为“公开工程助手。”；执行模式为chat；config.x={"flag":false,"number":0}'
    scope = {
        "tenant_id": "synthetic",
        "user_id": "alice",
        "session_id": "a" * 64,
        "agent_id": "business-target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 0,
        "baseline_digest": sources.digest(None),
    }
    row = {
        **{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
        "turn_id": "b" * 32,
        "request_id": "c" * 32,
        "state": "planning",
        "message": message,
        "turn_input_digest": "d" * 64,
        "assistant_result": None,
    }
    bundle = sources.build_bundle(scope, [row], current_turn_id=row["turn_id"], pending_action_id=None)
    return bundle, {"message": message, "history": [], "baseline": None, "capabilities": None}


def verify(bundle, plan, **changes):
    return bridge.validate_source_bundle(
        bundle,
        plan,
        **{"tenant": "synthetic", "subject": "human:alice", "session_id": "a" * 64, "turn_id": "b" * 32, **changes},
    )


def test_valid_business_target_is_not_mistaken_for_platform_run_agent():
    bundle, plan = original()
    assert bundle["scope"]["agent_id"] == "business-target"
    assert verify(bundle, plan) is None


@pytest.mark.parametrize(
    "change",
    [
        {"tenant": "other"},
        {"subject": "human:bob"},
        {"session_id": "e" * 64},
        {"turn_id": "f" * 32},
        {"subject": "alice"},
    ],
)
def test_owner_and_original_request_must_be_exact_human_scope(change):
    bundle, plan = original()
    with pytest.raises(bridge.ManagedBridgeError):
        verify(bundle, plan, **change)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda b: b["turns"][0].update(message="changed human"),
        lambda b: b["scope"].update(agent_id="different-business-target"),
        lambda b: b["scope"].update(session_revision=True),
        lambda b: b["eligible_human_turn_ids"].append("assistant"),
        lambda b: b["turns"][0].update(assistant_result={"decision": "clarify", "question": "injected"}),
    ],
)
def test_changed_whole_bundle_cannot_keep_old_integrity_or_human_provenance(mutation):
    bundle, plan = original()
    mutation(bundle)
    with pytest.raises(bridge.ManagedBridgeError):
        verify(bundle, plan)


def test_changed_actual_plan_input_cannot_use_unmodified_original_bundle():
    bundle, plan = original()
    plan["message"] += " different"
    with pytest.raises(bridge.ManagedBridgeError):
        verify(bundle, plan)


def test_old_binding_serializer_omits_none_new_bundle_and_old_version_rejects_it():
    bundle, plan = original()
    value = {
        "protocol": "managed-builder-input-v1",
        "session_id": "a" * 64,
        "turn_id": "b" * 32,
        "operator_role": "ADMIN",
        "definition_digest": "d" * 64,
        "plan_input": plan,
    }
    assert "source_bundle" not in Binding.model_validate(value).model_dump(mode="json")
    assert "source_bundle" not in Binding.model_validate({**value, "source_bundle": None}).model_dump(mode="json")
    with pytest.raises(ValueError):
        definition.initial_messages("synthetic", "a" * 64, "b" * 32, "ADMIN", plan, version="managed-builder-v21", source_bundle=bundle)


def test_new_initial_message_keeps_entire_bundle_and_canonical_original_data():
    bundle, plan = original()
    prior = deepcopy(bundle)
    messages = definition.initial_messages(
        "synthetic", "a" * 64, "b" * 32, "ADMIN", plan, version="managed-builder-v22", source_bundle=bundle
    )
    parsed = json.loads(messages[0]["content"])
    assert set(parsed) == {"protocol", "session_id", "turn_id", "definition_digest", "operator_role", "plan_input", "source_bundle"}
    assert sources.canonical(parsed["source_bundle"]) == sources.canonical(prior)
    assert sources.canonical(parsed["plan_input"]) == sources.canonical(plan)
    assert sources.canonical(bundle) == sources.canonical(prior)
