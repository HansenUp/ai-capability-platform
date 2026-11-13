"""Independent B0 attack/combination checks; no action is dispatched."""
from dataclasses import replace

import pytest

from console_api.builder_authorization import (
    BuilderAuthorizationError, CurrentAuthority, PendingConfirmation, PendingState,
    bind_action, verify_confirmation,
)
from console_api.builder_contracts import ACTION_REGISTRY, BuilderAction, parse_tool_call


def scenario():
    call = parse_tool_call({"action": "save_draft", "request_id": "r1", "agent_id": "target", "version": "v1",
                            "expected_revision": 4, "arguments": {"config": {"extension": {"keep": [1, False, None]}}}})
    actions = frozenset(BuilderAction)
    authority = CurrentAuthority("t1", "alice", actions, actions, actions, actions)
    record = PendingConfirmation("confirmation", bind_action(call, authority), 10, 20)
    return call, authority, record


def acknowledge(call, authority, record, **changes):
    return verify_confirmation(**({"confirmation_id": "confirmation", "call": call, "authority": authority,
        "current_revision": 4, "now": 15, "load_pending": lambda _: record} | changes))


def test_revision_must_use_frozen_binding_even_if_lookup_mutates_original_call():
    call, authority, record = scenario()
    def load(_):
        call.expected_revision = None
        return record
    with pytest.raises(BuilderAuthorizationError, match="revision"):
        acknowledge(call, authority, record, current_revision=5, load_pending=load)


@pytest.mark.parametrize("field", ["agent_id", "version", "request_id"])
def test_model_copy_non_json_envelope_cannot_be_coerced_before_validation(field):
    call, authority, _ = scenario()
    copied = call.model_copy(update={field: getattr(call, field).encode("utf-8")})
    with pytest.raises(ValueError):
        bind_action(copied, authority)


@pytest.mark.parametrize("field", ["user_actions", "tenant_actions", "builder_actions", "resource_actions"])
def test_confirmation_does_not_survive_current_policy_intersection_revocation(field):
    call, authority, record = scenario()
    new = replace(authority, **{field: frozenset({BuilderAction.READ_DRAFT})})
    with pytest.raises(BuilderAuthorizationError):
        acknowledge(call, new, record)


def test_same_parameters_and_request_do_not_cross_authenticated_tenant():
    call, authority, record = scenario()
    with pytest.raises(BuilderAuthorizationError):
        acknowledge(call, replace(authority, tenant_id="t2"), record)


def test_json_type_change_in_extension_requires_new_confirmation():
    call, authority, record = scenario()
    call.arguments["config"]["extension"]["keep"][1] = 0  # Python False == 0; JSON differs.
    with pytest.raises(BuilderAuthorizationError):
        acknowledge(call, authority, record)


def test_terminal_unknown_record_is_not_reusable_confirmation():
    call, authority, record = scenario()
    with pytest.raises(BuilderAuthorizationError):
        acknowledge(call, authority, replace(record, state=PendingState.UNKNOWN))


def test_model_prose_is_not_a_server_pending_record():
    call, authority, record = scenario()
    with pytest.raises(BuilderAuthorizationError):
        acknowledge(call, authority, record, load_pending=lambda _: {"approved": True, "binding": record.binding})


def test_b0_has_no_dispatcher_and_success_does_not_consume_or_write():
    call, authority, record = scenario()
    assert all(not entry.dispatcher_available for entry in ACTION_REGISTRY.values())
    checked = acknowledge(call, authority, record)
    assert checked == record.binding
    assert record.state is PendingState.PENDING
    assert call.arguments["config"]["extension"]["keep"] == [1, False, None]
