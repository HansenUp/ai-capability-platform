"""Parent-only tokenizer preflight of hash-frozen full prompt states; no generation."""
import argparse
import hashlib
import importlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", choices=["v22", "v23", "v24", "staged-v1", "staged-v2", "staged-v3", "staged-v4", "staged-v5", "staged-v6", "staged-v7", "staged-v8", "staged-v9"], required=True)
    parser.add_argument("--expected-states", type=int, choices=[2, 5], help="Explicit complete first-turn two-state or full five-state preflight; no synthetic padding")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(p) for family in ("services", "packages", "harness-adapters", "mcp-servers")
                   for p in (root / family).glob("*/src")]
    decision = importlib.import_module("runtime.execution.builder_staged_tool_policy_v9" if args.version == "staged-v9" else
                                       "runtime.execution.builder_staged_tool_policy_v8" if args.version == "staged-v8" else
                                       "runtime.execution.builder_staged_tool_policy_v7" if args.version == "staged-v7" else
                                       "runtime.execution.builder_staged_tool_policy_v6" if args.version == "staged-v6" else
                                       "runtime.execution.builder_staged_tool_policy_v5" if args.version == "staged-v5" else
                                       "runtime.execution.builder_staged_tool_policy_v4" if args.version == "staged-v4" else
                                       "runtime.execution.builder_staged_tool_policy_v3" if args.version == "staged-v3" else
                                       "runtime.execution.builder_staged_tool_policy_v2" if args.version == "staged-v2" else
                                       "runtime.execution.builder_staged_tool_policy_v1" if args.version == "staged-v1"
                                       else "runtime.execution.builder_tool_decision_" + args.version)
    expected_states = 5 if args.version in {"staged-v1", "staged-v2", "staged-v3", "staged-v4", "staged-v5", "staged-v6", "staged-v7", "staged-v8", "staged-v9"} else 4
    if args.expected_states is not None:
        expected_states = args.expected_states
    prepared = json.loads(args.prepared.read_text())
    assert not args.output.exists()
    sources = prepared.get("source_sha256", prepared.get("new_source_sha256", {}))
    assert sources
    for name, sha in sources.items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == sha
    for state in prepared["states"]:
        for name, sha in state["files"].items():
            assert hashlib.sha256((args.prepared.parent / name).read_bytes()).hexdigest() == sha
        assert state["expected_pins"] == decision.native_protocol_pins()
    lock = args.prepared.parent / "parent-tokenizer-once.lock"
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    resource, engine = decision.builder_model14, decision.engine
    previous = getattr(engine._thread_state, "deadline", None)
    started = time.monotonic()
    results = []
    try:
        budget = resource.PhaseBudget(started, 1800)
        engine._thread_state.deadline = budget.setup_deadline
        spec = resource.verify(deadline=budget.setup_deadline)
        with resource.inference_slot(budget.setup_deadline), tempfile.TemporaryDirectory(prefix="builder-budget-") as directory:
            snapshot = Path(directory)
            resource.snapshot(resource.root(), snapshot, spec, budget.setup_deadline)
            for state in prepared["states"]:
                response = engine._run([
                    str(snapshot / spec["tokenizer_executable"]), "-m", str(snapshot / spec["weight"]),
                    "-f", state["prompt"], "--ids", "--offline", "--no-escape"],
                    {"PATH": "/usr/bin:/bin", "HOME": directory, "TMPDIR": directory, "LC_ALL": "en_US.UTF-8"})
                ids = json.loads(response.stdout.strip())
                assert response.returncode == 0 and type(ids) is list and all(type(i) is int for i in ids)
                results.append({"stage": state["name"], "input_tokens": len(ids), "reserved_output_tokens": 512,
                                "context_tokens": spec["parameters"]["context_tokens"],
                                "fits": len(ids) + 512 < spec["parameters"]["context_tokens"],
                                "prompt_sha256": hashlib.sha256(Path(state["prompt"]).read_bytes()).hexdigest()})
    finally:
        engine._thread_state.deadline = previous
        value = {"protocol": "parent-whole-prompt-budget-v1", "version": args.version,
                 "qualification": False, "actual_native_inference": 0, "actual_tokenizer_calls": len(results),
                 "states": results, "all_fit": len(results) == expected_states and all(state["fits"] for state in results),
                 "elapsed_seconds": round(time.monotonic() - started, 3), "source_sha256": sources,
                 "static_pins": decision.native_protocol_pins(), "no_truncation": True}
        encoded = json.dumps(value, indent=2) + "\n"
        args.output.write_text(encoded)
        assert args.output.read_text() == encoded
        print(encoded)


if __name__ == "__main__":
    main()
