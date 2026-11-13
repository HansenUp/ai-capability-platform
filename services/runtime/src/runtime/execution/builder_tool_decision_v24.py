"""Explicit native-Qwen function adapter. Never registers or retries a Run."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import tempfile
import threading
import time
from copy import deepcopy
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from runtime.execution import builder_model14_resource_v24 as builder_model14
from runtime.execution import builder_qwen_tool_protocol_compact_v23 as protocol
from runtime.execution import builder_resource_diagnostics_v24 as resource_diagnostics
from runtime.execution import builder_tool_decision_v21 as old
from runtime.execution.builder_early_failure_diagnostics import checkpoint, early_failure_scope
from runtime.execution.builder_local_diagnostics import capture_failure
from runtime.execution.builder_plan_diagnostics import describe_failure

POLICY = "builder-managed-tool-decision-v24"
QUALIFICATION = "NOT_QUALIFIED"
MAX_NATIVE_CALLS = 8
PROJECTION_VERSION = "builder-managed-tool-prompt-v15"
TOOL_CATALOG_VERSION = "builder-managed-tool-catalog-v12"
CHOICE_CONTRACT_VERSION = old.CHOICE_CONTRACT_VERSION
NATIVE_PROTOCOL = protocol.PROTOCOL
SAMPLING_FORMAT = "gbnf-v1"
SYSTEM = protocol.SYSTEM_INSTRUCTIONS
engine = old.engine
CandidateRejected = old.CandidateRejected
DecisionError = old.DecisionError
choice_contract_digest = old.choice_contract_digest
raw_tool_definitions = old.raw_tool_definitions
check_call = old.check_call
compile_observed_intent = old.compile_observed_intent


class ToolDecisionInput(old.ToolDecisionInput):
    trajectory: list[dict]


class ProtocolPins(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    native_protocol: str
    native_template_sha256: str
    native_data_encoding: str
    native_compiler_digest: str


def _compiler():
    from runtime.execution import builder_native_grammar
    return builder_native_grammar


def native_protocol_pins():
    compiler = _compiler().compiler_digest()
    if type(compiler) is not str or re.fullmatch(r"[a-f0-9]{64}", compiler) is None:
        raise DecisionError("Pinned native grammar compiler unavailable")
    return {"native_protocol": NATIVE_PROTOCOL, "native_template_sha256": protocol.TEMPLATE_SHA256,
            "native_data_encoding": protocol.DATA_ENCODING, "native_compiler_digest": compiler}


def tool_catalog_digest():
    return old.digest({"version": TOOL_CATALOG_VERSION, "system": SYSTEM,
                       "raw_tools": raw_tool_definitions(), "protocol": NATIVE_PROTOCOL,
                       "tool_descriptions": protocol.TOOL_DESCRIPTIONS})


def build_input(plan_input, observations, *, step, remaining_tokens, remaining_seconds, remaining_native_calls, trajectory):
    base = old.build_input(plan_input, observations, step=step, remaining_tokens=remaining_tokens,
                           remaining_seconds=remaining_seconds, remaining_native_calls=remaining_native_calls)
    body = ToolDecisionInput.model_validate({**base.model_dump(mode="json"), "trajectory": trajectory})
    # A strict real pair for every observation, before native or compilation.
    protocol.render_prompt(body, body.trajectory)
    return body


def prompt(body):
    return protocol.render_prompt(body, body.trajectory)


def validation_schema(body):
    return protocol.call_schema(body)


def sampling_schema(body):
    return protocol.call_schema(body, sampling=True)


def prepare(body):
    compiler = _compiler()
    pins = native_protocol_pins()
    grammar = protocol.wrapped_grammar(compiler.compile_schema(json.dumps(
        sampling_schema(body), ensure_ascii=False, separators=(",", ":"))))
    return {"prompt": prompt(body), "grammar": grammar, "pins": pins,
            "validation_schema": validation_schema(body), "sampling_schema": sampling_schema(body)}


def verify_native_call(call, body):
    """Revalidate an event's decoded call; never manufacture a raw-output proof."""
    return protocol.parse_native("<tool_call>"+json.dumps(
        call, ensure_ascii=False, separators=(",", ":"), allow_nan=False)+"</tool_call>", body)[0]


parse_native = protocol.parse_native


def _infer_once(body, budget):
    if (os.getenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY") != POLICY
            or os.getenv("RUNTIME_BUILDER_MODEL") != builder_model14.MODEL):
        raise DecisionError("Explicit native Builder policy and locked model required")
    evidence = {"planning_policy": POLICY, "input_digest": old.digest(body.model_dump(mode="json")),
                "original_plan_input_digest": old.digest(body.plan_input.model_dump(mode="json")),
                "step": body.step, "remaining_tokens": body.remaining_tokens,
                "remaining_seconds": body.remaining_seconds, "remaining_native_calls": body.remaining_native_calls}
    engine._thread_state.deadline = budget.setup_deadline
    budget.phase = "model_verify"
    checkpoint("model_verify", evidence)
    spec = builder_model14.verify(deadline=budget.setup_deadline, cancel=getattr(engine._thread_state, "cancel", None))
    effective = deepcopy(spec["parameters"])
    effective.update(prompt_template=NATIVE_PROTOCOL, native_json_schema=False, native_gbnf=True,
                     sampling_format=SAMPLING_FORMAT)
    evidence.update(model_manifest_digest=spec["manifest_digest"], planner_manifest_digest=spec["manifest_digest"],
                    planner_resource_contract_digest=builder_model14.resource_contract_digest(),
                    resource_parameters=deepcopy(spec["parameters"]), parameters=effective,
                    model_selection=builder_model14.MODEL, resource_policy=builder_model14.POLICY)
    budget.phase = "prompt_projection"
    checkpoint("prompt_projection", evidence)
    prepared = prepare(body)
    formatted, grammar, pins = prepared["prompt"], prepared["grammar"], prepared["pins"]
    evidence.update(pins, prompt_sha256=hashlib.sha256(formatted.encode()).hexdigest(),
                    sampling_grammar_sha256=hashlib.sha256(grammar.encode()).hexdigest(),
                    schema_sha256=hashlib.sha256(grammar.encode()).hexdigest())
    resource_diagnostics.observe(budget, evidence)
    with builder_model14.inference_slot(budget.setup_deadline), tempfile.TemporaryDirectory(prefix="builder-native-functions-") as temp:
        snap = Path(temp)
        budget.phase = "snapshot"
        builder_model14.snapshot(builder_model14.root(), snap, spec, budget.setup_deadline)
        prompt_path, grammar_path = snap / "input.txt", snap / "sampling.gbnf"
        prompt_path.write_bytes(formatted.encode())
        grammar_path.write_bytes(grammar.encode())
        prompt_path.chmod(0o600)
        grammar_path.chmod(0o600)
        if prompt_path.read_bytes() != formatted.encode() or grammar_path.read_bytes() != grammar.encode():
            raise DecisionError("Native prompt or grammar write did not verify")
        env = {"PATH": "/usr/bin:/bin", "HOME": temp, "TMPDIR": temp, "LC_ALL": "en_US.UTF-8"}
        budget.phase = "tokenization"
        checkpoint("tokenization", evidence)
        tok = engine._run([str(snap/spec["tokenizer_executable"]), "-m", str(snap/spec["weight"]),
                           "-f", str(prompt_path), "--ids", "--offline", "--no-escape"], env)
        budget.phase = "tokenizer_parse"
        ids = json.loads(tok.stdout.strip())
        if tok.returncode or type(ids) is not list or not all(type(value) is int for value in ids):
            raise DecisionError("Native tokenizer evidence invalid")
        evidence["preflight_input_tokens"] = len(ids)
        budget.phase = "preflight"
        resource_diagnostics.observe(budget, evidence)
        if len(ids)+512 >= spec["parameters"]["context_tokens"] or len(ids)+512 > body.remaining_tokens:
            raise DecisionError("Full native function prompt exceeds budget; no truncation")
        budget.begin_native()
        evidence.update(budget.evidence())
        evidence["effective_timeout_seconds"] = budget.evidence()["native_budget_seconds"]
        budget.phase = "native_run"
        checkpoint("native_run", evidence)
        argv = [str(snap/spec["executable"]), "-m", str(snap/spec["weight"]), "-f", str(prompt_path),
                "-n", "512", "-c", str(spec["parameters"]["context_tokens"]), "-t", "4", "-tb", "4", "-ngl", "0", "--device", "none",
                "--no-kv-offload", "--no-op-offload", "--temp", "0", "--seed", "42", "--offline",
                "--no-conversation", "--no-display-prompt", "--no-context-shift", "--no-warmup", "--no-escape",
                "--simple-io", "--color", "off", "--log-colors", "off", "--perf", "--grammar-file", str(grammar_path)]
        result = engine._run(argv, env)
        evidence.update(budget.evidence())
        budget.phase = "native_returned"
    # Decode only the CLI's literal EOG display marker, never recover a JSON prefix.
    terminal = re.search(r"\s*\[end of text\]\s*$", result.stdout)
    raw = result.stdout[:terminal.start()].strip() if terminal else result.stdout.strip()
    inp = re.search(r"prompt eval time\s*=.*?/\s*(\d+)\s*tokens", result.stderr)
    out = re.search(r"(?<!prompt )eval time\s*=.*?/\s*(\d+)\s*runs", result.stderr)
    evidence.update(raw_output_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                    stdout_sha256=hashlib.sha256(result.stdout.encode()).hexdigest())
    if result.returncode or not terminal or not inp or not out or not raw or int(out[1]) >= 512:
        capture_failure(raw_native=raw, inference_evidence=evidence, failure_stage="inference_failure",
                        diagnostic={"reason_code": "NATIVE_INFERENCE_INCOMPLETE", "exception_kind": "value_error"})
        raise DecisionError("Native function sample incomplete; no retry")
    evidence.update(input_tokens=int(inp[1]), output_tokens=int(out[1]),
                    termination_evidence="cli-eog-display-marker", elapsed_seconds=round(time.monotonic()-budget.started, 3))
    return raw, evidence, grammar, spec["model_id"]


def generate_decision(body):
    previous = getattr(engine._thread_state, "deadline", None)
    budget = builder_model14.PhaseBudget(time.monotonic(), body.remaining_seconds)
    try:
        with early_failure_scope():
            try:
                raw, evidence, grammar, model = _infer_once(body, budget)
            except (ValueError, OSError, TimeoutError) as exc:
                resource_diagnostics.capture(budget, exc)
                raise
        try:
            decision, proof = protocol.evidence_for(raw, body, body.trajectory, grammar)
        except (ValueError, TypeError, KeyError) as exc:
            capture_failure(raw_native=raw, inference_evidence=evidence, failure_stage="tool_decision_parse",
                            diagnostic=describe_failure(exc, stage="tool_decision_parse"))
            raise DecisionError("Native function decision rejected; no action") from None
        evidence.update(proof, planning_policy=POLICY, fresh_inference=True, native_grammar_sampling=True,
                        sampling_format=SAMPLING_FORMAT, prompt_projection_version=PROJECTION_VERSION,
                        tool_catalog_version=TOOL_CATALOG_VERSION, tool_catalog_digest=tool_catalog_digest(),
                        execution_choice_version=CHOICE_CONTRACT_VERSION,
                        execution_choice_contract_digest=choice_contract_digest(),
                        execution_choice_digest=old.execution_choice_table(body.plan_input, body.observations)["choice_digest"],
                        context_origin="managed_run_tool_observations", model_decision=decision)
        return {**decision, "usage": {key: evidence[key] for key in ("input_tokens", "output_tokens")},
                "model": model, "evidence": evidence}
    finally:
        engine._thread_state.deadline = previous


async def next_action(body):
    body = body if isinstance(body, ToolDecisionInput) else ToolDecisionInput.model_validate(body)
    cancel = threading.Event()

    def worker():
        engine._thread_state.cancel = cancel
        try:
            return generate_decision(body)
        finally:
            engine._thread_state.cancel = None
            engine._thread_state.deadline = None

    task = asyncio.create_task(asyncio.to_thread(worker))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        cancel.set()
        try:
            await asyncio.shield(task)
        except (ValueError, OSError, asyncio.CancelledError):
            pass
        raise
