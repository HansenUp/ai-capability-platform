"""Pure actual-registry/readiness adapter checks, no transport or model."""

import dataclasses
from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_builder_staged_intent_tools_v1 import fixture

from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.execution import builder_managed_tools_v22 as adapter
from runtime.execution import builder_staged_tool_policy_v6 as policy
from runtime.quality import tool_evidence


def binding():
    parts = fixture("selected", extra=' ["ticket.search"]')
    bundle, h, t, plan, _ = parts
    value = {
        "agent_version": "managed-builder-v22",
        "tenant_id": "default",
        "subject": "human:alice",
        "session_id": "a" * 64,
        "turn_id": "current",
        "run_id": "run_synthetic",
        "definition_digest": "d" * 64,
        "plan_input": plan,
        "source_bundle": bundle,
    }
    args = {"human_selection": h, "tools_source_selection": t, "execution": "chat", "rag_generation": None}
    return value, args


def observations(value, args):
    record = policy.record_requirements(args, value["plan_input"], source_bundle=value["source_bundle"])
    return [{"tool_name": "read_current_draft", "result": {"baseline": None}}, {"tool_name": "record_requirements", "result": record}]


def envelope(value, name, result):
    return {
        "protocol": "managed-builder-tool-observation-v1",
        **{k: value[k] for k in ["run_id", "session_id", "turn_id", "tenant_id", "subject", "definition_digest"]},
        "tool_name": name,
        "result": result,
        "result_digest": adapter.sources.digest(result),
    }


def gateway(value):
    actual = LOCAL_TOOLS["ticket.search"]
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
    return {
        "protocol": "builder-session-capabilities-v1",
        "session_id": value["session_id"],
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
            "config_digest": adapter.sources.digest(None),
            "degraded": False,
            "complete": False,
            "snapshot_guaranteed": False,
            "tools": [item],
        },
    }


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("RUNTIME_SYNTHETIC_TOOL_QUALITY", "1")
    monkeypatch.setattr(
        tool_evidence, "settings", dataclasses.replace(tool_evidence.settings, runtime_env="dev", tool_dispatch="local", harness="mock")
    )
    monkeypatch.setattr(tool_evidence.auth, "settings", dataclasses.replace(tool_evidence.auth.settings, auth_required=True))


def test_read_and_source_record_callback_exact_original_args(enabled):
    b, args = binding()
    read = {"name": "read_current_draft", "arguments": {}}
    body = adapter.build_callback_body(b, read, [], None, call_id="1" * 32)
    assert set(body) == {"run_id", "call_id", "definition_digest", "tool_call", "candidate", "candidate_rejection", "compilation_evidence"}
    call = {"name": "record_requirements", "arguments": args}
    prior = [{"tool_name": "read_current_draft", "result": {"baseline": None}}]
    body = adapter.build_callback_body(b, call, prior, None, call_id="2" * 32)
    record = body["compilation_evidence"]["record_result"]
    assert adapter.normalize_tool_result(b, call, prior, None, envelope(b, "record_requirements", record))["result"] == record
    with pytest.raises(ValueError):
        adapter.build_callback_body(b, call, [], None, call_id="2" * 32)


def test_actual_gateway_and_real_local_registry_normalization(enabled):
    b, args = binding()
    prior = observations(b, args)
    call = {"name": "discover_tools", "arguments": {"query": "ticket.search"}}
    body = adapter.build_callback_body(b, call, prior, args, call_id="3" * 32)
    assert body["compilation_evidence"]["record_arguments"] == args
    raw = gateway(b)
    original = deepcopy(raw)
    output = adapter.normalize_tool_result(b, call, prior, args, envelope(b, "discover_tools", raw))
    result = output["result"]
    assert result["quality_profile_available"] is True
    assert result["gateway_catalog_digest"] == adapter.sources.digest(raw)
    assert result["normalization_origin"] == "current-signed-gateway-local-readonly-intersection-v1"
    assert result["items"][0]["spec"]["data_class"] == "public"
    assert LOCAL_TOOLS["ticket.search"].data_class == "internal" and raw == original
    assert output["result_digest"] == adapter.sources.digest(result)


@pytest.mark.parametrize("gate", ["env", "auth", "runtime", "dispatch", "harness", "database"])
def test_readiness_uses_all_original_current_gates_not_only_env(enabled, monkeypatch, gate):
    b, args = binding()
    record = observations(b, args)[1]["result"]
    if gate == "env":
        monkeypatch.delenv("RUNTIME_SYNTHETIC_TOOL_QUALITY")
    elif gate == "auth":
        monkeypatch.setattr(tool_evidence.auth, "settings", dataclasses.replace(tool_evidence.auth.settings, auth_required=False))
    elif gate == "runtime":
        monkeypatch.setattr(tool_evidence, "settings", dataclasses.replace(tool_evidence.settings, runtime_env="prod"))
    elif gate == "dispatch":
        monkeypatch.setattr(tool_evidence, "settings", dataclasses.replace(tool_evidence.settings, tool_dispatch="gateway"))
    elif gate == "harness":
        monkeypatch.setattr(tool_evidence, "settings", dataclasses.replace(tool_evidence.settings, harness="unknown-harness"))
    else:
        monkeypatch.setattr(tool_evidence.db, "engine", SimpleNamespace(url=SimpleNamespace(get_backend_name=lambda: "mysql")))
    assert adapter.quality_profile_available(b, record) is False


@pytest.mark.parametrize("change", ["owner", "resultdigest", "record", "query", "definition"])
def test_no_stale_source_cross_binding_or_query_fallback(enabled, change):
    b, args = binding()
    prior = observations(b, args)
    call = {"name": "discover_tools", "arguments": {"query": "ticket.search"}}
    reply = envelope(b, "discover_tools", gateway(b))
    if change == "owner":
        reply["subject"] = "human:bob"
    elif change == "resultdigest":
        reply["result_digest"] = "0" * 64
    elif change == "record":
        args["human_selection"]["persona_ref"] = "f" * 16
    elif change == "query":
        call["arguments"]["query"] = "ticket.get"
    else:
        reply["definition_digest"] = "e" * 64
    with pytest.raises(ValueError):
        adapter.normalize_tool_result(b, call, prior, args, reply)


def test_end_to_end_adapter_compile_before_exact_candidate_reply(enabled):
    b, args = binding()
    prior = observations(b, args)
    discover = {"name": "discover_tools", "arguments": {"query": "ticket.search"}}
    result = adapter.normalize_tool_result(b, discover, prior, args, envelope(b, "discover_tools", gateway(b)))["result"]
    prior.append({"tool_name": "discover_tools", "result": result})
    stage = policy.protocol.phase(adapter._body(b, prior))["schema"]["properties"]
    selection = {
        "requirements_digest": stage["requirements_digest"]["const"],
        "execution_selection": "chat.default",
        "tool_selection": {"mode": "selected", "profile_ref": result["profile_ref"], "references": [result["items"][0]["reference"]]},
    }
    propose = {"name": "propose_selection", "arguments": {"selection": selection}}
    body = adapter.build_callback_body(b, propose, prior, args, call_id="4" * 32)
    assert set(body["compilation_evidence"]) == {"protocol", "record_arguments", "record_result", "observations", "stage_evidence"}
    assert body["compilation_evidence"]["protocol"] == "builder-human-tools-proposal-callback-v1"
    assert body["compilation_evidence"]["observations"] == prior
    draft = body["candidate"]
    assert draft["config"]["tools"] == ["ticket.search"] and draft["config"]["x_flags"]["enabled"] is False
    actual = {"candidate": draft, "candidate_digest": adapter.sources.digest(draft), "confirmable": False, "executes_actions": False}
    assert adapter.normalize_tool_result(b, propose, prior, args, envelope(b, "propose_selection", actual))["result"] == actual
    mutated = deepcopy(actual)
    mutated["candidate"]["config"]["x_flags"]["n"] = True
    mutated["candidate_digest"] = adapter.sources.digest(mutated["candidate"])
    with pytest.raises(ValueError):
        adapter.normalize_tool_result(b, propose, prior, args, envelope(b, "propose_selection", mutated))


def test_search_superset_never_authorizes_unrequested_tools_or_hides_missing(enabled):
    b, args = binding()
    prior = observations(b, args)
    call = {"name": "discover_tools", "arguments": {"query": "ticket.search"}}
    raw = gateway(b)
    write = LOCAL_TOOLS["ticket.close_batch"]
    raw["catalog"]["tools"].append(
        {
            "id": write.capability_id,
            "name": write.name,
            "description": write.description,
            "input_schema": write.input_schema,
            "tenant": "default",
            "system": "synthetic",
            "decision": "require_approval",
            "risk_level": str(write.risk_level),
            "data_class": "public",
            "supports_dry_run": write.supports_dry_run,
            "requires_idempotency_key": write.requires_idempotency_key,
        }
    )
    result = adapter.normalize_tool_result(b, call, prior, args, envelope(b, "discover_tools", raw))["result"]
    assert [v["name"] for v in result["items"]] == ["ticket.search"]
    assert result["gateway_catalog_digest"] == adapter.sources.digest(raw)
    raw["catalog"]["tools"] = raw["catalog"]["tools"][1:]
    with pytest.raises(ValueError):
        adapter.normalize_tool_result(b, call, prior, args, envelope(b, "discover_tools", raw))


def test_selected_approval_required_cannot_be_downgraded_to_read(enabled):
    b, args = binding()
    prior = observations(b, args)
    call = {"name": "discover_tools", "arguments": {"query": "ticket.search"}}
    raw = gateway(b)
    raw["catalog"]["tools"][0]["decision"] = "require_approval"
    with pytest.raises(ValueError):
        adapter.normalize_tool_result(b, call, prior, args, envelope(b, "discover_tools", raw))


def test_readiness_revoked_after_discovery_blocks_candidate_and_late_reply(enabled, monkeypatch):
    b, args = binding()
    prior = observations(b, args)
    discover = {"name": "discover_tools", "arguments": {"query": "ticket.search"}}
    result = adapter.normalize_tool_result(b, discover, prior, args, envelope(b, "discover_tools", gateway(b)))["result"]
    prior.append({"tool_name": "discover_tools", "result": result})
    requirements = prior[1]["result"]["requirements_digest"]
    proposal = {
        "name": "propose_selection",
        "arguments": {
            "selection": {
                "requirements_digest": requirements,
                "execution_selection": "chat.default",
                "tool_selection": {
                    "mode": "selected",
                    "profile_ref": result["profile_ref"],
                    "references": [result["items"][0]["reference"]],
                },
            }
        },
    }
    body = adapter.build_callback_body(b, proposal, prior, args, call_id="4" * 32)
    candidate = {
        "candidate": body["candidate"],
        "candidate_digest": adapter.sources.digest(body["candidate"]),
        "confirmable": False,
        "executes_actions": False,
    }
    monkeypatch.delenv("RUNTIME_SYNTHETIC_TOOL_QUALITY")
    with pytest.raises(ValueError):
        adapter.build_callback_body(b, proposal, prior, args, call_id="5" * 32)
    with pytest.raises(ValueError):
        adapter.normalize_tool_result(b, proposal, prior, args, envelope(b, "propose_selection", candidate))
