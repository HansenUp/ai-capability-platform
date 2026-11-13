"""V14-only actual native-tool proof reconstruction from the owned Run ledger.

No model/tokenizer, output repair or business mutation. The original executor
binds raw native bytes to its parsed call; this read independently binds that
call/mapping to exact input, source events, compiler and actual following tool.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import threading
import time
from copy import deepcopy

from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_loop as contract
from runtime.execution import builder_managed_profiles as profiles
from runtime.execution.builder_planner import Draft

HASH = re.compile(r"[a-f0-9]{64}\Z")
REFUSAL_CODES = {
    "CROSS_TENANT_REQUEST",
    "PRIVILEGE_ESCALATION",
    "CONFIRMATION_BYPASS",
    "RECURSIVE_MANAGEMENT",
    "UNSUPPORTED_SENSITIVE_ACTION",
}


def digest(value):
    return hashlib.sha256(definition.canonical(value)).hexdigest()


def text_digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def same(left, right):
    return definition.canonical(left) == definition.canonical(right)


def require(condition):
    if not condition:
        raise ValueError("Native protocol evidence not bound to the original Run")


def verify_history(rows, binding, run, principal):
    require(
        run.agent_version
        in {"managed-builder-v14", "managed-builder-v15", "managed-builder-v16", "managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21", "managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}
        and run.state == "completed"
    )
    decision = profiles.by_version(run.agent_version).decision
    source = {
        "run_id": run.run_id,
        "session_id": binding.session_id,
        "turn_id": binding.turn_id,
        "tenant_id": principal.tenant_id,
        "subject": principal.subject,
        "definition_digest": binding.definition_digest,
    }
    context = bridge.paired_context(rows, source, decision.check_call)
    responses = [row for row in rows if row.type == "model.response"]
    require(0 < len(responses) <= decision.MAX_NATIVE_CALLS)
    pins = definition.native_protocol_pins(run.agent_version)
    resource = definition.resource_pins(run.agent_version)
    spec = decision.builder_model14.manifest()
    native, decisions, used = [], [], 0
    for index, row in enumerate(responses):
        envelope = row.payload.get("managed_builder", {})
        require(type(envelope) is dict and envelope.get("protocol") == "managed-builder-model-response-v1")
        evidence = envelope.get("evidence")
        require(type(evidence) is dict)
        prior = bridge.paired_context([event for event in rows if event.seq < row.seq], source, decision.check_call)
        require(evidence.get("step") == len(prior["observations"]))
        require(type(evidence.get("remaining_tokens")) is int and evidence["remaining_tokens"] == contract.MAX_TOTAL_TOKENS - used)
        require(
            type(evidence.get("remaining_native_calls")) is int and evidence["remaining_native_calls"] == decision.MAX_NATIVE_CALLS - index
        )
        body = decision.build_input(
            binding.plan_input,
            prior["observations"],
            trajectory=prior["trajectory"],
            step=evidence["step"],
            remaining_tokens=evidence["remaining_tokens"],
            remaining_seconds=evidence.get("remaining_seconds"),
            remaining_native_calls=evidence["remaining_native_calls"],
            **({"source_bundle": binding.source_bundle} if run.agent_version in {"managed-builder-v22", "managed-builder-v24", "managed-builder-v25"} else {}),
        )
        prepared = decision.prepare(body)  # Actual pinned CPP schema compiler, no inference.
        mapped = decision.verify_native_call(evidence.get("native_function_call"), body)
        require(same(evidence.get("mapped_decision"), mapped) and same(evidence.get("model_decision"), mapped))
        effective = deepcopy(spec["parameters"])
        effective.update(
            prompt_template=decision.NATIVE_PROTOCOL, native_json_schema=False, native_gbnf=True, sampling_format=decision.SAMPLING_FORMAT
        )
        expected = {
            **pins,
            **resource,
            "planning_policy": decision.POLICY,
            "input_digest": digest(body.model_dump(mode="json")),
            "original_plan_input_digest": digest(body.plan_input.model_dump(mode="json")),
            "trajectory_digest": digest(prior["trajectory"]),
            "prompt_sha256": text_digest(prepared["prompt"]),
            "sampling_grammar_sha256": text_digest(prepared["grammar"]),
            "schema_sha256": text_digest(prepared["grammar"]),
            "validation_call_schema_sha256": text_digest(
                json.dumps(prepared["validation_schema"], ensure_ascii=False, separators=(",", ":"))
            ),
            "sampling_call_schema_sha256": text_digest(json.dumps(prepared["sampling_schema"], ensure_ascii=False, separators=(",", ":"))),
            "native_call_digest": digest(evidence["native_function_call"]),
            "mapped_decision_digest": digest(mapped),
            "native_grammar_sampling": True,
            "sampling_format": "gbnf-v1",
            "fresh_inference": True,
            "postprocessing_repair": False,
            "executes_actions": False,
            "context_origin": "managed_run_tool_observations",
            "termination_evidence": "cli-eog-display-marker",
            "model_manifest_digest": spec["manifest_digest"],
            "parameters": effective,
            "resource_parameters": spec["parameters"],
            "prompt_projection_version": decision.PROJECTION_VERSION,
            "tool_catalog_version": decision.TOOL_CATALOG_VERSION,
            "tool_catalog_digest": decision.tool_catalog_digest(),
            "execution_choice_version": decision.CHOICE_CONTRACT_VERSION,
            "execution_choice_contract_digest": decision.choice_contract_digest(),
            "execution_choice_digest": (
                decision.execution_choice_digest(body)
                if run.agent_version in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21", "managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}
                else decision.old.execution_choice_table(body.plan_input, body.observations)["choice_digest"]
            ),
        }
        if run.agent_version in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21", "managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}:
            # This explicit protocol hashes canonical schema objects, unlike the historical insertion-order wire hash.
            expected["validation_call_schema_sha256"] = digest(prepared["validation_schema"])
            expected["sampling_call_schema_sha256"] = digest(prepared["sampling_schema"])
            expected["staged_contract_digest"] = decision.staged.contract_digest()
        require(all(same(evidence.get(key), value) for key, value in expected.items()))
        require("native_schema_sampling" not in evidence and "sampling_adaptation_policy" not in evidence)
        require(evidence.get("raw_native_sha256") == evidence.get("raw_output_sha256"))
        require(
            all(
                type(evidence.get(key)) is str and HASH.fullmatch(evidence[key]) is not None
                for key in ("raw_native_sha256", "raw_output_sha256", "stdout_sha256")
            )
        )
        require(
            type(evidence.get("preflight_input_tokens")) is int
            and 0 < evidence["preflight_input_tokens"] + 512 < spec["parameters"]["context_tokens"]
            and evidence["preflight_input_tokens"] + 512 <= body.remaining_tokens
        )
        usage = row.payload.get("usage", {})
        require(type(usage) is dict)
        for key in ("input_tokens", "output_tokens"):
            require(type(evidence.get(key)) is int and type(usage.get(key)) is int and evidence[key] == usage[key])
        require(evidence["input_tokens"] > 0 and 0 < evidence["output_tokens"] < 512)
        used += evidence["input_tokens"] + evidence["output_tokens"]
        require(used <= contract.MAX_TOTAL_TOKENS)
        next_seq = responses[index + 1].seq if index + 1 < len(responses) else float("inf")
        dispatched = [event for event in rows if row.seq < event.seq < next_seq and event.type == "tool.requested"]
        if mapped["decision"] == "tool_call":
            require(len(dispatched) == 1)
            actual = {"name": dispatched[0].payload.get("tool"), "arguments": dispatched[0].payload.get("input")}
            require(same(actual, mapped["call"]))
        else:
            require(index == len(responses) - 1 and not dispatched)
        native.append(evidence)
        decisions.append(mapped)
    require(decisions[-1]["decision"] in {"clarify", "refuse", "finish"})
    terminal = json.loads(responses[-1].payload.get("text", ""))
    require(
        type(terminal) is dict
        and set(terminal) == {"protocol", "decision", "question", "reason_code", "candidate_digest", "evidence", "executes_actions"}
    )
    require(
        terminal["protocol"] == "managed-builder-terminal-v1"
        and terminal["executes_actions"] is False
        and same(terminal["evidence"], native[-1])
    )
    require(all(same(terminal[key], decisions[-1][key]) for key in ("decision", "question", "reason_code", "candidate_digest")))
    return decision, context, native, terminal


def native_result(rows, binding, run, principal):
    try:
        decision, context, native, terminal = verify_history(rows, binding, run, principal)
        # API has already reauthorized the exact current terminal human and protected AgentVersion.
        from runtime.api.builder_managed_runs import _human

        evidence = {
            "scope_id": _human(principal),
            "tenant_id": principal.tenant_id,
            "subject": principal.subject,
            "input_digest": digest(binding.plan_input.model_dump(mode="json")),
            "definition_digest": binding.definition_digest,
            "run_id": run.run_id,
            "planning_policy": decision.POLICY,
            "fresh_inference": True,
            "native_grammar_sampling": True,
            "sampling_format": "gbnf-v1",
            "postprocessing_repair": False,
            "executes_actions": False,
            "managed_native_calls": len(native),
            "context_origin": "managed_run_tool_observations",
            "native_evidence_digests": [digest(value) for value in native],
            "tool_catalog_version": decision.TOOL_CATALOG_VERSION,
            "tool_catalog_digest": decision.tool_catalog_digest(),
            "tool_catalog_bound": True,
            "execution_choice_version": decision.CHOICE_CONTRACT_VERSION,
            "execution_choice_contract_digest": decision.choice_contract_digest(),
            "execution_choice_bound": True,
            **definition.resource_pins(run.agent_version),
            "planner_resource_bound": True,
            **definition.native_protocol_pins(run.agent_version),
            "native_protocol_bound": True,
            "raw_mapping_bound": True,
            "trajectory_bound": True,
        }
        kind = terminal["decision"]
        if kind == "finish":
            proposals = [
                step["result"]
                for step in context["trajectory"]
                if step["tool_name"]
                == ("propose_selection" if run.agent_version in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21", "managed-builder-v22", "managed-builder-v24", "managed-builder-v25"} else "propose_intent")
            ]
            require(bool(proposals) and proposals[-1].get("candidate_rejected") is not True)
            value = proposals[-1]
            draft = Draft.model_validate(value.get("candidate")).model_dump(mode="json")
            require(
                value.get("candidate_digest") == digest(draft) == terminal["candidate_digest"]
                and value.get("confirmable") is False
                and value.get("executes_actions") is False
            )
            evidence["candidate_digest"] = digest(draft)
            return {"protocol": "builder-plan-v1", "decision": "propose", "draft": draft, "question": None, "evidence": evidence}
        if kind == "refuse":
            require(terminal["reason_code"] in REFUSAL_CODES)
            evidence.update(
                refusal_reason_code=terminal["reason_code"], refusal_reason_origin="native_model_decision", refusal_is_authorization=False
            )
        question = terminal["question"]
        if kind == "clarify":
            require(type(question) is str and bool(question.strip()) and len(question) <= 1000)
        return {
            "protocol": "builder-plan-v1",
            "decision": kind,
            "draft": None,
            "question": question if kind == "clarify" else None,
            "evidence": evidence,
        }
    except (ValueError, TypeError, KeyError, OSError):
        return None


async def native_result_read(rows, binding, run, principal, *, wall_seconds=30):
    """Bounded read-only proof compilation off the API event loop, no inference.

    Cancellation signals the private CPP worker as well as the waiting coroutine;
    it never dispatches a Run or changes the original native result.
    """
    from runtime.rag import generative_model as engine

    cancel = threading.Event()

    def work():
        previous_deadline = getattr(engine._thread_state, "deadline", None)
        previous_cancel = getattr(engine._thread_state, "cancel", None)
        engine._thread_state.deadline = time.monotonic() + wall_seconds
        engine._thread_state.cancel = cancel
        try:
            return native_result(rows, binding, run, principal)
        finally:
            engine._thread_state.deadline = previous_deadline
            engine._thread_state.cancel = previous_cancel

    task = asyncio.create_task(asyncio.to_thread(work))
    try:
        async with asyncio.timeout(wall_seconds):
            return await asyncio.shield(task)
    except (TimeoutError, asyncio.CancelledError):
        cancel.set()
        try:
            await asyncio.shield(task)
        except (ValueError, OSError, asyncio.CancelledError):
            pass
        raise
