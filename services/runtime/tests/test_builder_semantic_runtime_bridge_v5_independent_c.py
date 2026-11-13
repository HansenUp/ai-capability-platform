"""Independent response binding checks; no native model or actual Runtime Run."""

from copy import deepcopy

import pytest
from test_auth import idp  # noqa: F401 - explicit signed-JWT fixture
from test_builder_confirmation_result_v1 import signed_example

from ai_contract import builder_context_transport as transport
from runtime.execution.builder_confirmation_result_v1 import consume_signed_response, digest


@pytest.mark.parametrize("mutation", ["expired", "future", "rotated_key", "swapped_identity", "self_hash_only", "same_run", "role"])
def test_real_proof_required_for_exact_child_and_human(monkeypatch, mutation):
    monkeypatch.setattr(transport.time, "time", lambda: 10000)
    response, proof, expected, child = signed_example(monkeypatch)
    original = deepcopy(response)
    if mutation == "expired":
        monkeypatch.setattr(transport.time, "time", lambda: 10091)
    elif mutation == "future":
        monkeypatch.setattr(transport.time, "time", lambda: 9984)
    elif mutation == "rotated_key":
        monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "22" * 32)
    elif mutation == "swapped_identity":
        expected["user_id"] = "different-human"
    elif mutation == "self_hash_only":
        response["observation"]["saved_revision"] = 999
        response["observation"]["observation_digest"] = digest(
            {k: v for k, v in response["observation"].items() if k != "observation_digest"}
        )
    elif mutation == "same_run":
        child = expected["parent_run_id"]
    role = "PLATFORM_ADMIN" if mutation == "role" else "ADMIN"
    with pytest.raises(ValueError):
        consume_signed_response(response, proof=proof, expected=expected, current_run_id=child, operator_role=role)
    if mutation != "self_hash_only":
        assert response == original


@pytest.mark.parametrize("extract_version", [5, 6, 7, 8, 9])
def test_real_v5_runner_and_broker_scripted_discovery_then_proposal(
    client, monkeypatch, idp, record_property, extract_version, transport_capture=False, content_only=False  # noqa: F811
):  # noqa: F811
    """Real DB/Runner/Broker and signed source; scripted native bytes, model0."""
    import json
    from uuid import uuid4

    import httpx
    from sqlalchemy import select

    from ai_contract import builder_human_sources_v1 as sources
    from ai_contract.builder_managed_transport import HEADER, sign_packet, verify_packet
    from runtime.execution import builder_semantic_managed_v1 as managed
    from runtime.harness import registry
    from runtime.harness.builder_semantic_v5 import SemanticBuilderHarness
    from runtime.loop import runner
    from runtime.run import invariant
    from runtime.state import db

    semantic = managed.semantic_of({"extract_protocol": f"builder-semantic-extract-v{extract_version}"})
    tenant, sid, tid = uuid4().hex, uuid4().hex, uuid4().hex
    credential = idp.token({"sub": "alice", "tenant": tenant})
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "00" * 32)
    monkeypatch.setenv("RUNTIME_EXTERNAL_VALIDATION_ENABLED", "1")
    monkeypatch.setenv("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION", "1")
    for kind in ("CHAT", "EMBEDDING", "RERANK"):
        monkeypatch.setenv(f"RUNTIME_EXTERNAL_{kind}_BASE_URL", "http://127.0.0.1:9998/v1")
        monkeypatch.setenv(f"RUNTIME_EXTERNAL_{kind}_MODEL", "scripted-engineering")
        monkeypatch.setenv(f"RUNTIME_EXTERNAL_{kind}_API_KEY", "synthetic-not-real")
    monkeypatch.setenv("RUNTIME_BUILDER_CONSOLE_URL", "http://127.0.0.1:9997")
    values = {
        "system_prompt": "Engineering source only." if extract_version == 5 else "Independent quote engineering source.",
        "model_alias": "local-engineering",
        "harness": "mock",
        "config": '{"tools":[]}',
    }
    message = "\n".join(f"{k}={v}" for k, v in values.items())
    if extract_version in {7, 8, 9}:
        values["system_prompt"] = "Independent resource engineering source."
        message = (
            "Persona: " + values["system_prompt"] + " Choose the current authorized executable text profile. "
            "Propose compatible runtime configuration separately."
        )
    scope = {
        "tenant_id": tenant,
        "user_id": "alice",
        "session_id": sid,
        "agent_id": "target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 0,
        "baseline_digest": sources.digest(None),
    }
    turn = {
        "turn_id": tid,
        "request_id": "engineering-request",
        "tenant_id": tenant,
        "user_id": "alice",
        "session_id": sid,
        "agent_id": "target",
        "version": "1",
        "session_revision": 1,
        "state": "planning",
        "message": message,
        "turn_input_digest": sources.digest(message),
        "assistant_result": None,
    }
    bundle = sources.build_bundle(scope, [turn], current_turn_id=tid, pending_action_id=None)
    context = {"tenant_id": tenant, "user_id": "alice", "session_id": sid, "agent_id": "target", "version": "1"}
    if extract_version in {7, 8, 9}:
        profile = {
            "profile_id": "local-standalone-generation-v1",
            "model_alias": "local-qwen",
            "harness": "mock",
            "config": {
                "data_class": "public",
                "tools": [],
                "local_generation": {"policy": "locked-local-chat-v1", "model_digest": "a" * 64},
            },
            "model_id": "signed-engineering-local-profile",
            "revision": "b" * 40,
            "manifest_digest": "a" * 64,
        }
        capabilities = {
            "protocol": "builder-planning-context-v1",
            "complete": False,
            "selection_is_authorization": False,
            "models": {"status": "verified_matches", "items": [profile]},
        }
        capabilities["context_digest"] = sources.digest(capabilities)
        context.update(
            protocol="builder-planning-context-response-v1",
            baseline_revision=0,
            baseline_digest=sources.digest(None),
            capabilities=capabilities,
            complete=False,
        )
    bound = {
        "protocol": managed.INPUT,
        "phase": "planning",
        "session_id": sid,
        "turn_id": tid,
        "operator_role": "ADMIN",
        "bundle": bundle,
        "baseline": None,
        "context": context,
        "contract_digest": semantic.contract_digest(),
        "confirmation": None,
    }
    if extract_version in {6, 7, 8, 9}:
        bound["extract_protocol"] = semantic.PROTOCOL
    ref = sources.source_catalog(bundle)["items"][0]["source_ref"]
    fields = []
    for field, value in values.items():
        if extract_version in {7, 8, 9}:
            mode = "set" if field == "system_prompt" else "template_pending" if field == "config" else "select_resource"
            quote = (
                value
                if field == "system_prompt"
                else "Propose compatible runtime configuration separately."
                if field == "config"
                else "Choose the current authorized executable text profile."
            )
            fields.append(
                {
                    "field": field,
                    "mode": mode,
                    "source": {"ref": ref, "quote": quote, "pointer": None},
                    "supersedes": None,
                    "role_scope": "configuration_value",
                    "resource_ref": None if field == "system_prompt" else sources.digest(profile),
                }
            )
            continue
        start = message.index(value, message.index(field + "="))
        fields.append(
            {
                "field": field,
                "mode": "set",
                "source": (
                    {"ref": ref, "start": start, "end": start + len(value), "pointer": "" if field == "config" else None}
                    if extract_version == 5
                    else {"ref": ref, "quote": value, "pointer": "" if field == "config" else None}
                ),
                "supersedes": None,
                "role_scope": "configuration_value",
            }
        )
    wire = {
        "protocol": semantic.PROTOCOL,
        "operation": "create",
        "decision": "extract",
        "question": None,
        "clarification_reason": None,
        "fields": fields,
    }
    if extract_version in {8, 9}:
        wire = {
            **{key: value for key, value in wire.items() if key != "fields"},
            "resource_ref": sources.digest(profile),
            "edits": {
                item["field"]: {
                    "m": item["mode"],
                    "q": item["source"]["quote"],
                    "p": item["source"]["pointer"],
                    "s": item["supersedes"],
                    "r": item["role_scope"],
                    "h": item["source"]["ref"],
                }
                for item in fields
            },
        }
    decisions, callbacks = [], []
    confirmation_expected = {}

    async def decide():
        decisions.append("scripted-no-native")
        return {
            "model": "scripted-engineering",
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {"tool_calls": [{"function": {"name": semantic.native_function()["name"], "arguments": json.dumps(wire)}}]},
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }

    captured_requests = []
    if transport_capture:
        from runtime.harness import builder_semantic_v5 as semantic_harness

        monkeypatch.setenv("EGRESS_ALLOWLIST", "http://127.0.0.1:9998")

        async def model_transport(request):
            assert str(request.url) == "http://127.0.0.1:9998/v1/chat/completions"
            packet = json.loads(request.content)
            captured_requests.append(packet)
            assert packet["tools"] == [{"type": "function", "function": semantic.native_function()}]
            assert packet["max_tokens"] == 512
            assert packet["stream"] is False
            if extract_version == 9:
                assert packet["tool_choice"] == {"type": "function", "function": {"name": semantic.native_function()["name"]}}
            else:
                assert "tool_choice" not in packet
            response = await decide()
            message = response["choices"][0]["message"]
            message["role"] = "assistant"
            call = message["tool_calls"][0]
            call.update(id="independent-transport-call", type="function")
            if content_only:
                response["choices"][0] = {
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": json.dumps(wire)},
                }
            return httpx.Response(200, json=response)

        monkeypatch.setattr(semantic_harness, "_transport", httpx.MockTransport(model_transport))
    adapter = SemanticBuilderHarness(decide=None if transport_capture else decide)
    monkeypatch.setitem(registry._REGISTRY, managed.HARNESS, adapter)

    def callback(request):
        packet = json.loads(request.content)
        if "/confirmation-observation/" in request.url.path:
            packet = {
                "protocol": "builder-confirmation-bridge-request-v1",
                "purpose": "confirmation-observation",
                "direction": "request",
                "session_id": sid,
                "turn_id": tid,
                "operator_role": "ADMIN",
                "body": packet,
            }
        verify_packet(request.headers[HEADER], packet, tenant=tenant, subject="human:alice", session_id=sid)
        assert packet["operator_role"] == "ADMIN"
        callbacks.append(packet)
        if packet["purpose"] == "confirmation-observation":
            observed = {
                "protocol": "builder-confirmation-observation-v1",
                **confirmation_expected,
                "state": "completed",
                "saved_revision": 1,
                "authorizes_actions": False,
                "executes_actions": False,
                "requires_resource_reauthorization": True,
            }
            observed["observation_digest"] = sources.digest(observed)
            value = {
                "protocol": "builder-confirmation-bridge-response-v1",
                "purpose": "confirmation-observation",
                "direction": "response",
                "session_id": sid,
                "turn_id": tid,
                "operator_role": "ADMIN",
                "binding": packet["body"],
                "observation": observed,
            }
            return httpx.Response(
                200, json=value, headers={HEADER: sign_packet(value, tenant=tenant, subject="human:alice", session_id=sid)}
            )
        assert packet["purpose"] == "semantic-current-source"
        value = {
            "protocol": "builder-semantic-source-response-v1",
            "purpose": "semantic-current-source",
            "direction": "response",
            "request": packet,
            "bundle": bundle,
            "baseline": None,
            "context": context,
        }
        return httpx.Response(200, json=value, headers={HEADER: sign_packet(value, tenant=tenant, subject="human:alice", session_id=sid)})

    monkeypatch.setattr(managed, "_transport", httpx.MockTransport(callback))
    original_execute = managed.execute
    tool_errors = []

    async def monitored_execute(*args, **kwargs):
        try:
            return await original_execute(*args, **kwargs)
        except Exception as exc:
            tool_errors.append(repr(exc))
            raise

    monkeypatch.setattr(managed, "execute", monitored_execute)

    async def run():
        fields = managed.canonical_fields(tenant, "planning", protocol=semantic.PROTOCOL)
        agent = db.AgentVersion(**fields, status="draft", rollout_percent=0, skills_lock=[])
        async with db.SessionLocal() as session:
            session.add(agent)
            await session.commit()
        messages = [{"role": "user", "content": sources.canonical(bound)}]
        rid = await runner.create_run(
            agent, "human:alice", "semantic-builder:" + sid, rollout="managed-builder:" + tid, initial_messages=messages
        )
        async with db.SessionLocal() as session:
            session.add(db.RunInput(run_id=rid, messages=messages, fingerprint=invariant.message_hash(messages)))
            await session.commit()
        streamed = [
            e async for e in runner.drive(rid, agent, "human:alice", messages, credential=credential, credential_subject="human:alice")
        ]
        async with db.SessionLocal() as session:
            stored = await session.get(db.Run, rid)
            events = list(
                (await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == rid).order_by(db.RunEventRow.seq))).all()
            )
        return rid, stored.state, [(e.type, e.payload) for e in events], streamed

    rid, state, events, streamed = client.portal.call(run)
    if content_only:
        assert state == "failed"
        assert len(captured_requests) == 1 and len(decisions) == 1
        assert [p["tool"] for typ, p in events if typ == "tool.requested"] == ["discover_current_semantic_context"]
        assert json.dumps(wire) in [
            payload.get("semantic_response", payload.get("managed_builder", {}))
            .get("raw_response", {})
            .get("choices", [{}])[0]
            .get("message", {})
            .get("content")
            for typ, payload in events
            if typ in {"model.response", "run.error"}
        ]
        assert adapter._credentials == {} and adapter._tasks == {} and rid not in managed.RAW
        record_property("content_only_native_contract_failed_closed", True)
        record_property("native_calls", 0)
        return
    assert state == "completed", (
        state,
        [(t, p) for t, p in events if t in {"run.error", "run.state_changed"}],
        [getattr(e, "message", type(e).__name__) for e in streamed],
    )
    assert [p["tool"] for typ, p in events if typ == "tool.requested"] == [
        "discover_current_semantic_context",
        semantic.native_function()["name"],
    ]
    assert len(decisions) == 1 and len(callbacks) >= 2
    observed = client.portal.call(managed.observations, rid)
    assert observed[-1]["result"]["binding"]["candidate_preview"]["system_prompt"] == values["system_prompt"]
    assert observed[-1]["result"]["authorizes_actions"] is False
    if extract_version in {7, 8, 9}:
        binding = observed[-1]["result"]["binding"]
        assert binding["candidate_preview"]["config"] == {}
        assert binding["candidate_preview"]["model_alias"] == profile["model_alias"]
        assert binding["saveable"] is binding["confirmable"] is binding["authorizes_actions"] is False
        assert binding["value_origins_separate"] is True
        if extract_version in {8, 9}:
            assert binding["original_wire"] == wire
            assert binding["derived_wire_is_model_output"] is False
            assert binding["derived_v7_wire"]["protocol"] == "builder-semantic-extract-v7"
            assert binding["source_wire_digest"] == sources.digest(wire)
            if extract_version == 9:
                assert binding["derived_v8_is_model_output"] is False
                assert binding["role_policy"] == "configuration-request-is-unverified-role-claim-v1"
                assert binding["derived_v8_wire"] == {**wire, "protocol": "builder-semantic-extract-v8"}
    assert credential not in json.dumps(events)
    assert adapter._credentials == {} and adapter._tasks == {} and rid not in managed.RAW
    confirmation_expected.update(
        {
            "tenant_id": tenant,
            "user_id": "alice",
            "session_id": sid,
            "turn_id": tid,
            "parent_run_id": rid,
            "action_id": "synthetic-human-action",
            "payload_digest": "b" * 64,
            "candidate_digest": sources.digest(observed[-1]["result"]["binding"]["candidate_preview"]),
            "agent_id": "target",
            "version": "1",
        }
    )
    child_binding = {**deepcopy(bound), "phase": "confirmation", "confirmation": confirmation_expected}

    async def confirm():
        child_agent = db.AgentVersion(
            **managed.canonical_fields(tenant, "confirmation", protocol=semantic.PROTOCOL),
            status="draft",
            rollout_percent=0,
            skills_lock=[],
        )
        async with db.SessionLocal() as session:
            session.add(child_agent)
            await session.commit()
        messages = [{"role": "user", "content": sources.canonical(child_binding)}]
        child_id = await runner.create_run(
            child_agent, "human:alice", "semantic-builder:" + sid, rollout="managed-builder:" + tid, initial_messages=messages
        )
        async with db.SessionLocal() as session:
            session.add(db.RunInput(run_id=child_id, messages=messages, fingerprint=invariant.message_hash(messages)))
            await session.commit()
        streamed = [
            e
            async for e in runner.drive(
                child_id, child_agent, "human:alice", messages, credential=credential, credential_subject="human:alice"
            )
        ]
        async with db.SessionLocal() as session:
            parent = await session.get(db.Run, rid)
            child = await session.get(db.Run, child_id)
            rows = list(
                (await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == child_id).order_by(db.RunEventRow.seq))).all()
            )
        return child_id, parent.state, child.state, [(e.type, e.payload) for e in rows], streamed

    child_id, parent_state, child_state, child_events, child_streamed = client.portal.call(confirm)
    assert child_id != rid and parent_state == child_state == "completed", (
        parent_state,
        child_state,
        [(t, p) for t, p in child_events if t in {"run.error", "run.state_changed"}],
        [getattr(e, "message", type(e).__name__) for e in child_streamed],
        tool_errors,
    )
    assert [p["tool"] for typ, p in child_events if typ == "tool.requested"] == ["read_confirmation_result"]
    child_results = client.portal.call(managed.observations, child_id)
    result = child_results[-1]["result"]
    assert result["parent_run_id"] == rid and result["run_id"] == child_id and result["action_id"] == confirmation_expected["action_id"]
    assert result["same_run_resume"] is result["authorizes_actions"] is result["executes_actions"] is False
    assert len(decisions) == 1
    assert credential not in json.dumps(child_events)
    assert not adapter._credentials and not adapter._tasks and child_id not in managed.RAW

    async def tamper_child_input():
        assert (await managed.load_binding(child_id, subject="human:alice", tenant=tenant, terminal=True))["state"] == "completed"
        async with db.SessionLocal() as session:
            stored = await session.get(db.RunInput, child_id)
            changed = {**deepcopy(child_binding), "operator_role": "PLATFORM_ADMIN"}
            stored.messages = [{"role": "user", "content": sources.canonical(changed)}]
            stored.fingerprint = invariant.message_hash(stored.messages)
            await session.commit()
        with pytest.raises(ValueError):
            await managed.load_binding(child_id, subject="human:alice", tenant=tenant, terminal=True)

    client.portal.call(tamper_child_input)
    record_property("extract_protocol", semantic.PROTOCOL)
    record_property("planning_parent_run", rid)
    record_property("confirmation_child_run", child_id)
    record_property("parent_state_before_tamper", parent_state)
    record_property("child_state_before_tamper", child_state)
    record_property("scripted_decisions", len(decisions))
    record_property("native_calls", 0)
    record_property("actual_external_client_mocktransport", transport_capture)
    if transport_capture:
        assert len(captured_requests) == 1
    record_property("signed_source_callbacks", len(callbacks))
    record_property("RunInput_created_hash_mutation_rejected", True)


@pytest.mark.parametrize("failure", ["error", "cancel"])
async def test_harness_terminal_error_or_cancel_cleans_private_state(monkeypatch, failure):
    import asyncio
    from types import SimpleNamespace

    from runtime.execution import builder_semantic_managed_v1 as managed
    from runtime.harness.builder_semantic_v5 import SemanticBuilderHarness

    rid = "run_" + "9" * 20
    adapter = SemanticBuilderHarness()
    adapter._credentials[rid] = "synthetic-transient-token"
    adapter._native_sent.add(rid)
    managed.RAW[rid] = {"engineering": "private-original-response"}

    async def unavailable(*args, **kwargs):
        if failure == "cancel":
            raise asyncio.CancelledError()
        raise ValueError("source-not-current")

    monkeypatch.setattr(managed, "load_binding", unavailable)
    events = [e async for e in adapter.run_turn(SimpleNamespace(session_id=rid), None, [], [], [])]
    assert events[-1].stop_reason == ("cancelled" if failure == "cancel" else "error")
    assert not adapter._credentials and not adapter._native_sent and not adapter._tasks and rid not in managed.RAW


@pytest.mark.parametrize("version", [5, 6, 7, 8, 9])
def test_real_runner_external_client_named_tool_policy_boundary(client, monkeypatch, idp, record_property, version):  # noqa: F811
    """Actual ExternalValidationClient transport, scripted HTTP only, no inference."""
    test_real_v5_runner_and_broker_scripted_discovery_then_proposal(
        client, monkeypatch, idp, record_property, version, transport_capture=True
    )


def test_real_runner_named_tool_content_only_is_not_wrapped(client, monkeypatch, idp, record_property):  # noqa: F811
    test_real_v5_runner_and_broker_scripted_discovery_then_proposal(
        client, monkeypatch, idp, record_property, 9, transport_capture=True, content_only=True
    )
