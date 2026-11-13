"""Synthetic contract tests; no Gateway authorization or model execution claimed."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from ai_contract import ToolSpec
from runtime.execution import builder_tool_intent_v1 as t
from runtime.quality.tool_configuration import resolve

SCOPE = {
    "tenant_id": "default",
    "subject": "human:alice",
    "session_id": "a" * 64,
    "agent_id": "target",
    "version": "1",
    "session_revision": 0,
    "baseline_digest": "b" * 64,
}


def spec():
    return ToolSpec(name="ticket.search", description="synthetic read", capability_id="cap.ticket.search", data_class="public")


def selected():
    obs = t.observe_tools(SCOPE, [spec()], quality_profile_available=True)
    req = {"mode": "selected", "names": ["ticket.search"]}
    sel = {"mode": "selected", "profile_ref": obs["profile_ref"], "references": [obs["items"][0]["reference"]]}
    return req, sel, obs


@pytest.mark.parametrize("mode,expected", [("none", "none"), ("inherit", "inherit_default"), ("keep", "selected")])
def test_effective_legacy_modes_preserve_opaque(mode, expected):
    cfg = {"tools": ["ticket.get"], "x": {"false": False, "integer": 1, "float": 1.0, "null": None}}
    original = deepcopy(cfg)
    result = t.apply_configuration(cfg, {"mode": mode}, {"mode": mode})
    assert resolve(result).mode == expected
    assert result["x"] == cfg["x"] and type(result["x"]["float"]) is float
    assert cfg == original


def test_selected_requires_actual_pinned_observation():
    req, sel, obs = selected()
    with pytest.raises(t.ToolClarification, match="DISCOVERY_REQUIRED"):
        t.resolve_selection(req, sel)
    out = t.apply_configuration({}, req, sel, observation=obs, expected_scope=SCOPE)
    assert out == {"tools": ["ticket.search"], "quality_tools": {"policy": "local-readonly-tools-v1"}}
    assert obs["selection_is_authorization"] is False


@pytest.mark.parametrize("kind", ["standalone", "rag"])
def test_selected_cannot_silently_replace_model(kind):
    req, sel, obs = selected()
    with pytest.raises(t.ToolClarification, match="INCOMPATIBLE"):
        t.apply_configuration({}, req, sel, observation=obs, expected_scope=SCOPE, execution_kind=kind)


def test_scope_and_spec_revocation_fail_closed():
    req, sel, obs = selected()
    changed = {**SCOPE, "subject": "human:bob"}
    with pytest.raises(t.ToolAuthorityChanged):
        t.validate_observation(obs, expected_scope=changed)
    removed = t.observe_tools(SCOPE, [], quality_profile_available=True)
    with pytest.raises(t.ToolAuthorityChanged):
        t.recheck_selection(req, sel, planned_observation=obs, current_observation=removed, planned_scope=SCOPE, current_scope=SCOPE)
    forged = deepcopy(obs)
    forged["items"][0]["spec"]["data_class"] = "confidential"
    forged["observation_digest"] = t.digest({k: v for k, v in forged.items() if k != "observation_digest"})
    with pytest.raises(t.ToolAuthorityChanged):
        t.validate_observation(forged, expected_scope=SCOPE)


def test_revision_refresh_is_not_cached_authority():
    req, sel, obs = selected()
    fresh = {**SCOPE, "session_revision": 1}
    current = t.observe_tools(fresh, [spec()], quality_profile_available=True)
    assert (
        t.recheck_selection(req, sel, planned_observation=obs, current_observation=current, planned_scope=SCOPE, current_scope=fresh)[
            "mode"
        ]
        == "selected"
    )


@pytest.mark.parametrize(
    "invalid_request", [{"mode": "selected", "names": ["ticket.search", "ticket.search"]}, {"mode": "none", "names": []}, {"mode": "other"}]
)
def test_invalid_typed_request(invalid_request):
    with pytest.raises(ValidationError):
        t.REQUEST.validate_python(invalid_request)


def test_profile_unavailable_and_conflict_not_fallback():
    req, sel, obs = selected()
    unavailable = t.observe_tools(SCOPE, [spec()], quality_profile_available=False)
    with pytest.raises(t.ToolClarification, match="UNAVAILABLE"):
        t.resolve_selection(req, sel, observation=unavailable, expected_scope=SCOPE)
    with pytest.raises(t.ToolClarification, match="CONFLICT"):
        t.apply_configuration({"quality_tools": {"policy": t.PROFILE_ID}}, {"mode": "none"}, {"mode": "none"})


def test_gateway_scope_intersection_and_no_permission_fallback():
    tool = spec()
    item = {
        "id": tool.capability_id,
        "name": tool.name,
        "tenant": "default",
        "decision": "allow",
        "input_schema": tool.input_schema,
        "risk_level": "read",
        "data_class": "public",
        "supports_dry_run": False,
        "requires_idempotency_key": False,
    }
    catalog = {
        "tenant_id": "default",
        "subject": "human:alice",
        "agent_id": "target",
        "version": "1",
        "source": "gateway_policy_search",
        "config_digest": SCOPE["baseline_digest"],
        "degraded": False,
        "complete": False,
        "snapshot_guaranteed": False,
        "tools": [item],
    }
    env = {
        "protocol": "builder-session-capabilities-v1",
        "session_id": SCOPE["session_id"],
        "tenant_id": "default",
        "user_id": "alice",
        "agent_id": "target",
        "version": "1",
        "category": "tools",
        "selection_is_authorization": False,
        "status": "verified_current_catalog",
        "catalog": catalog,
    }
    assert (
        t.observe_gateway_catalog(env, expected_scope=SCOPE, local_specs=[tool], quality_profile_available=True)["items"][0]["name"]
        == tool.name
    )
    bad = deepcopy(env)
    bad["catalog"]["tools"][0]["decision"] = "deny"
    with pytest.raises(t.ToolClarification, match="NO_AUTHORIZED_MATCH"):
        t.observe_gateway_catalog(bad, expected_scope=SCOPE, local_specs=[tool], quality_profile_available=True)
    bad = deepcopy(env)
    bad["catalog"]["tools"][0]["requires_idempotency_key"] = 0
    with pytest.raises(t.ToolAuthorityChanged):
        t.observe_gateway_catalog(bad, expected_scope=SCOPE, local_specs=[tool], quality_profile_available=True)


def test_real_builder_session_32hex_is_supported_without_scope_widening():
    scope = {**SCOPE, "session_id": "a" * 32}
    assert t.observe_tools(scope, [spec()], quality_profile_available=True)["scope"] == scope
    for sid in ["a" * 31, "a" * 65, "z" * 32]:
        with pytest.raises(ValidationError):
            t.Scope.model_validate({**scope, "session_id": sid})


def test_real_registry_internal_fallback_requires_actual_public_gateway():
    from runtime.assemble.assembler import LOCAL_TOOLS

    # Exact real local descriptor, not a fabricated public replacement.
    actual = LOCAL_TOOLS["ticket.search"]
    assert actual.data_class == "internal"
    item = {
        "id": actual.capability_id,
        "name": actual.name,
        "tenant": "default",
        "decision": "allow",
        "input_schema": actual.input_schema,
        "risk_level": "read",
        "data_class": "public",
        "supports_dry_run": actual.supports_dry_run,
        "requires_idempotency_key": False,
    }
    env = {
        "protocol": "builder-session-capabilities-v1",
        "session_id": SCOPE["session_id"],
        "tenant_id": "default",
        "user_id": "alice",
        "agent_id": "target",
        "version": "1",
        "category": "tools",
        "selection_is_authorization": False,
        "status": "verified_current_catalog",
        "catalog": {
            "tenant_id": "default",
            "subject": "human:alice",
            "agent_id": "target",
            "version": "1",
            "source": "gateway_policy_search",
            "config_digest": SCOPE["baseline_digest"],
            "degraded": False,
            "complete": False,
            "snapshot_guaranteed": False,
            "tools": [item],
        },
    }
    observation = t.observe_gateway_catalog(env, expected_scope=SCOPE, local_specs=[actual], quality_profile_available=True)
    assert observation["items"][0]["spec"]["data_class"] == "public"
    assert actual.data_class == "internal"  # Never mutate fallback registry.
    denied = deepcopy(env)
    denied["catalog"]["tools"][0]["data_class"] = "internal"
    with pytest.raises(t.ToolAuthorityChanged):
        t.observe_gateway_catalog(denied, expected_scope=SCOPE, local_specs=[actual], quality_profile_available=True)
    with pytest.raises(t.ToolAuthorityChanged):
        t.observe_gateway_catalog(
            env,
            expected_scope=SCOPE,
            local_specs=[actual.model_copy(update={"data_class": "confidential"})],
            quality_profile_available=True,
        )
