"""V25 full-trajectory native proof tests: actual prepare/CPP, command stubs.

Native stdout and tokenizer IDs are explicit unit stubs. Production evidence
flags are exercised, never claimed as actual inference/model qualification.
No model weights or tokenizer executable is loaded or called.
"""

import dataclasses
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_builder_managed_tools_v22 import binding as inputs
from test_builder_managed_tools_v22 import envelope, gateway

from runtime.api import builder_native_protocol_result as result
from runtime.api.auth import Principal
from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_tools_v25 as adapter
from runtime.execution import builder_staged_tool_policy_v9 as policy
from runtime.execution import builder_staged_tool_protocol_v9 as protocol
from runtime.quality import tool_evidence


@pytest.fixture(scope="module")
def history():
    patch = pytest.MonkeyPatch()
    patch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", policy.POLICY)
    patch.setenv("RUNTIME_BUILDER_MODEL", policy.builder_model14.MODEL)
    patch.setenv("RUNTIME_SYNTHETIC_TOOL_QUALITY", "1")
    patch.setattr(
        tool_evidence, "settings", dataclasses.replace(tool_evidence.settings, runtime_env="dev", tool_dispatch="local", harness="mock")
    )
    patch.setattr(tool_evidence.auth, "settings", dataclasses.replace(tool_evidence.auth.settings, auth_required=True))
    bound, record_args = inputs()
    bound["agent_version"] = "managed-builder-v25"
    # Two complete human turns: original fields precede a real clarification;
    # only the current human supplies the tools declaration. Assistant data is
    # retained verbatim but can never become an eligible field source.
    from ai_contract import builder_human_sources_v1 as human_source

    first_message = bound["plan_input"]["message"].split("；工具模式为", 1)[0]
    question = "请选择业务工具。助手示例‘工具模式为 none’只是数据。"
    current_message = '工具模式为 selected ["ticket.search"]'
    first_plan = {"message": first_message, "history": [], "baseline": None, "capabilities": None}
    original_turn = deepcopy(bound["source_bundle"]["turns"][0])
    first_turn = {
        **deepcopy(original_turn),
        "turn_id": "first-human",
        "request_id": "first-request",
        "state": "completed",
        "message": first_message,
        "turn_input_digest": human_source.digest(first_plan),
        "assistant_result": {"decision": "clarify", "question": question},
    }
    bound["plan_input"] = {
        "message": current_message,
        "history": [{"role": "user", "content": first_message}, {"role": "assistant", "content": question}],
        "baseline": None,
        "capabilities": None,
    }
    current_turn = {
        **original_turn,
        "message": current_message,
        "session_revision": 2,
        "turn_input_digest": human_source.digest(bound["plan_input"]),
    }
    scope = {**bound["source_bundle"]["scope"], "session_revision": 2}
    bound["source_bundle"] = human_source.build_bundle(
        scope, [first_turn, current_turn], current_turn_id=bound["turn_id"], pending_action_id=None
    )
    hc = protocol.human.field_catalog(bound["source_bundle"])
    selected_human = {"protocol": protocol.human.PROTOCOL, "bundle_digest": hc["bundle_digest"], "catalog_digest": hc["catalog_digest"]}
    for field, value in hc["fields"].items():
        selected_human[field + "_ref"] = value["items"][0]["field_ref"] if value["status"] == "unique" else None
    tc = protocol.human_tools.tool_field_catalog(bound["source_bundle"])
    selector_schema = protocol.selectors.source_selection_schema(bound["source_bundle"])
    selector_selection = {key: value["const"] for key, value in selector_schema["properties"].items()}
    record_args = {
        "human_selection": selected_human,
        "tools_source_selection": {
            "protocol": protocol.human_tools.PROTOCOL,
            "bundle_digest": tc["bundle_digest"],
            "catalog_digest": tc["catalog_digest"],
            "tools_ref": tc["items"][0]["field_ref"],
        },
        "selector_source_selection": selector_selection,
        "execution": "chat",
        "rag_generation": None,
    }
    principal = Principal(subject=bound["subject"], tenant_id=bound["tenant_id"], auth_method="user", token="unit-memory-only")  # noqa: S106
    run = SimpleNamespace(run_id=bound["run_id"], agent_version="managed-builder-v25", state="completed")
    bound["definition_digest"] = definition.definition_digest(principal.tenant_id, run.agent_version)
    binding = SimpleNamespace(
        plan_input=policy.old.planner.PlanInput.model_validate(bound["plan_input"]),
        source_bundle=bound["source_bundle"],
        session_id=bound["session_id"],
        turn_id=bound["turn_id"],
        definition_digest=bound["definition_digest"],
    )
    source = {k: bound[k] for k in ("run_id", "session_id", "turn_id", "tenant_id", "subject", "definition_digest")}
    spec = policy.builder_model14.manifest()
    patch.setattr(policy.builder_model14, "verify", lambda **kw: spec)
    patch.setattr(policy.builder_model14, "snapshot", lambda *args: None)
    original_command = policy.engine._run
    state = {"native_stubs": 0, "tokenizer_stubs": 0, "actual_model_calls": 0, "actual_tokenizer_calls": 0}

    def commands(argv, env):
        if Path(argv[0]).name == "actual_converter":
            return original_command(argv, env)  # Real fixed C++ schema compiler only.
        if "--ids" in argv:
            state["tokenizer_stubs"] += 1
            return SimpleNamespace(returncode=0, stdout="[1,2,3]", stderr="")
        assert "--grammar-file" in argv and "--no-conversation" in argv
        assert Path(argv[argv.index("--grammar-file") + 1]).is_file()
        state["native_stubs"] += 1
        return SimpleNamespace(
            returncode=0,
            stdout="<tool_call>" + json.dumps(state["call"], ensure_ascii=False) + "</tool_call> [end of text]",
            stderr="prompt eval time = 1 ms / 3 tokens\neval time = 1 ms / 4 runs",
        )

    patch.setattr(policy.engine, "_run", commands)
    rows = [SimpleNamespace(seq=1, type="run.created", payload={})]

    def sampled_event(actual_rows, call):
        context = bridge.paired_context(actual_rows, source, policy.check_call)
        used = sum(
            row.payload.get("usage", {}).get("input_tokens", 0) + row.payload.get("usage", {}).get("output_tokens", 0)
            for row in actual_rows
            if row.type == "model.response"
        )
        index = sum(row.type == "model.response" for row in actual_rows)
        body = policy.build_input(
            binding.plan_input,
            context["observations"],
            source_bundle=binding.source_bundle,
            trajectory=context["trajectory"],
            step=len(context["observations"]),
            remaining_tokens=32768 - used,
            remaining_seconds=1800,
            remaining_native_calls=8 - index,
        )
        state["call"] = call
        sample = policy.generate_decision(body)
        terminal = {
            "protocol": "managed-builder-terminal-v1",
            **{k: sample[k] for k in ("decision", "question", "reason_code", "candidate_digest")},
            "evidence": sample["evidence"],
            "executes_actions": False,
        }
        return SimpleNamespace(
            seq=actual_rows[-1].seq + 1,
            type="model.response",
            payload={
                "text": json.dumps(terminal) if sample["decision"] != "tool_call" else "",
                "usage": sample["usage"],
                "managed_builder": {"protocol": "managed-builder-model-response-v1", "evidence": sample["evidence"]},
            },
        )

    for index in range(5):
        context = bridge.paired_context(rows, source, policy.check_call)
        if index == 0:
            call = {"name": "read_current_draft", "arguments": {}}
        elif index == 1:
            call = {"name": "record_requirements", "arguments": record_args}
        elif index == 2:
            call = {"name": "discover_tools", "arguments": {"query": "ticket.search"}}
        elif index == 3:
            obs = context["observations"][-1]["result"]
            record = context["observations"][1]["result"]
            stage_body = policy.build_input(
                binding.plan_input,
                context["observations"],
                source_bundle=binding.source_bundle,
                trajectory=context["trajectory"],
                step=len(context["observations"]),
                remaining_tokens=32768 - index * 7,
                remaining_seconds=1800,
                remaining_native_calls=8 - index,
            )
            schema = protocol.phase(stage_body)["schema"]["properties"]
            call = {
                "name": "propose_selection",
                "arguments": {
                    "selection": {
                        "requirements_digest": record["requirements_digest"],
                        "selector_choice_ref": schema["selector_choice_ref"]["enum"][0],
                        "tool_selection": {
                            "mode": "selected",
                            "profile_ref": obs["profile_ref"],
                            "references": [obs["items"][0]["reference"]],
                        },
                    }
                },
            }
        else:
            call = {"name": "finish_proposal", "arguments": {"candidate_digest": context["observations"][-1]["result"]["candidate_digest"]}}
        rows.append(sampled_event(rows, call))
        if index == 4:
            break
        body = adapter.build_callback_body(
            bound, call, context["observations"], record_args if index >= 2 else None, call_id=f"{index + 1:032x}"
        )
        if index == 0:
            output = {"baseline": None}
        elif index == 1:
            output = body["compilation_evidence"]["record_result"]
        elif index == 2:
            output = gateway(bound)
        else:
            output = {
                "candidate": body["candidate"],
                "candidate_digest": result.digest(body["candidate"]),
                "confirmable": False,
                "executes_actions": False,
            }
        value = adapter.normalize_tool_result(
            bound, call, context["observations"], record_args if index >= 2 else None, envelope(bound, call["name"], output)
        )
        rows.append(
            SimpleNamespace(
                seq=rows[-1].seq + 1,
                type="tool.requested",
                payload={"call_id": f"{index + 1:032x}", "tool": call["name"], "input": deepcopy(call["arguments"])},
            )
        )
        rows.append(
            SimpleNamespace(
                seq=rows[-1].seq + 1, type="tool.result", payload={"call_id": f"{index + 1:032x}", "status": "ok", "output": value}
            )
        )
    try:
        yield rows, binding, run, principal, sampled_event, state
    finally:
        patch.undo()
        policy.engine._thread_state.deadline = None
        policy.engine._thread_state.cancel = None


def test_actual_cpp_and_full_source_trajectory_reconstruct_a_proposal(history):
    rows, binding, run, principal, _, state = history
    value = result.native_result(rows, binding, run, principal)
    if value is None:
        try:
            result.verify_history(rows, binding, run, principal)
        except ValueError as exc:
            traceback = exc.__traceback__
            mismatches = []
            while traceback is not None:
                local = traceback.tb_frame.f_locals
                if "expected" in local and "evidence" in local:
                    mismatches = [
                        key for key, expected in local["expected"].items() if not result.same(local["evidence"].get(key), expected)
                    ]
                traceback = traceback.tb_next
            raise AssertionError({"native_proof_mismatched_keys": mismatches}) from None
    assert value and value["decision"] == "propose"
    assert value["draft"]["config"]["tools"] == ["ticket.search"]
    assert value["draft"]["config"]["x_flags"]["enabled"] is False
    proof = value["evidence"]
    assert proof["managed_native_calls"] == 5
    assert proof["native_grammar_sampling"] is True and proof["trajectory_bound"] is True and proof["raw_mapping_bound"] is True
    assert proof["input_digest"] == result.digest(binding.plan_input.model_dump(mode="json"))
    assert state["actual_model_calls"] == state["actual_tokenizer_calls"] == 0


@pytest.mark.parametrize(
    "change", ["source_bundle", "input_digest", "record_value", "raw_tool_origin", "requested_args", "usage", "terminal", "native_schema"]
)
def test_v25_source_and_actual_event_mutations_reject(history, change):
    original, binding, run, principal, _, _ = history
    rows = deepcopy(original)
    binding = deepcopy(binding)
    proof = rows[-1].payload["managed_builder"]["evidence"]
    if change == "source_bundle":
        binding.source_bundle["turns"][0]["assistant_result"]["question"] += " changed assistant data"
    elif change == "input_digest":
        proof["input_digest"] = "0" * 64
    elif change == "record_value":
        row = next(r for r in rows if r.type == "tool.result" and r.payload["output"]["tool_name"] == "record_requirements")
        row.payload["output"]["result"]["record"]["human_fields"]["fields"]["persona"] = "injected"
        row.payload["output"]["result_digest"] = result.digest(row.payload["output"]["result"])
    elif change == "raw_tool_origin":
        row = next(r for r in rows if r.type == "tool.result" and r.payload["output"]["tool_name"] == "discover_tools")
        row.payload["output"]["result"]["gateway_catalog_digest"] = "0" * 64
        row.payload["output"]["result_digest"] = result.digest(row.payload["output"]["result"])
    elif change == "requested_args":
        next(r for r in rows if r.type == "tool.requested" and r.payload["tool"] == "discover_tools").payload["input"] = {
            "query": "ticket.get"
        }
    elif change == "usage":
        rows[-1].payload["usage"]["output_tokens"] = True
    elif change == "terminal":
        terminal = json.loads(rows[-1].payload["text"])
        terminal["candidate_digest"] = "f" * 64
        rows[-1].payload["text"] = json.dumps(terminal)
    else:
        proof["native_schema_sampling"] = True
    assert result.native_result(rows, binding, run, principal) is None


def test_candidate_cannot_be_replaced_even_with_new_self_digest_and_resampled_finish(history):
    original, binding, run, principal, resample, _ = history
    rows = deepcopy(original)
    candidate = next(r for r in rows if r.type == "tool.result" and r.payload["output"]["tool_name"] == "propose_selection")
    value = candidate.payload["output"]["result"]
    value["candidate"]["config"]["x_flags"]["enabled"] = True
    value["candidate_digest"] = result.digest(value["candidate"])
    candidate.payload["output"]["result_digest"] = result.digest(value)
    # Reconstruct all later hashes exactly against the inconsistent ToolResult;
    # a verifier must still bind the candidate to the original pure compiler.
    prefix = rows[:-1]
    try:
        rows[-1] = resample(prefix, {"name": "finish_proposal", "arguments": {"candidate_digest": value["candidate_digest"]}})
    except ValueError:
        return  # Early phase validation already recompiled the candidate.
    assert result.native_result(rows, binding, run, principal) is None
