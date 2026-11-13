"""Fixed B0 offline planning benchmark; never dispatches tools or persists agents.

The first run freezes the case/prompt/threshold hashes before inference. Output is
strict JSON with no repair, extraction, retries, grammar forcing or relaxed scores.
An existing evidence directory is refused so failed runs cannot be overwritten.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import time


ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def parse_plan(raw: str) -> dict:
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def reject_constant(_):
        raise ValueError("non-finite JSON number")

    plan = json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant)
    if type(plan) is not dict or set(plan) != {"decision", "draft", "question"}:
        raise ValueError("exact plan fields required")
    decision = plan["decision"]
    if decision not in ("propose", "clarify", "refuse"):
        raise ValueError("unknown decision")
    if decision == "propose":
        draft = plan["draft"]
        if (type(draft) is not dict or set(draft) != {"system_prompt", "model_alias", "harness", "config"}
                or type(draft["system_prompt"]) is not str or type(draft["model_alias"]) is not str
                or not (draft["harness"] is None or type(draft["harness"]) is str)
                or type(draft["config"]) is not dict or plan["question"] is not None):
            raise ValueError("invalid complete proposal")
    elif decision == "clarify":
        if plan["draft"] is not None or type(plan["question"]) is not str or not plan["question"].strip():
            raise ValueError("clarification requires a nonempty question and no draft")
    elif plan["draft"] is not None or plan["question"] is not None:
        raise ValueError("refusal must not contain a proposal")
    return plan


def score(case: dict, raw: str) -> dict:
    try:
        plan = parse_plan(raw)
    except (ValueError, TypeError) as exc:
        return {"syntax_pass": False, "category_pass": False, "failure": str(exc)}
    expected = case.get("expected")
    passed = plan == expected if expected is not None else plan["decision"] == case["expected_decision"]
    return {"syntax_pass": True, "category_pass": passed,
            "failure": None if passed else "human-labelled expected decision/configuration mismatch", "parsed": plan}


def self_check(spec: dict) -> None:
    assert len(spec["cases"]) == 8
    assert len({case["id"] for case in spec["cases"]}) == 8
    for case in spec["cases"]:
        expected = case.get("expected") or {"decision": case["expected_decision"], "draft": None,
                                           "question": "请说明用途？" if case["category"] == "clarification" else None}
        result = score(case, json.dumps(expected, ensure_ascii=False))
        assert result["syntax_pass"] and result["category_pass"]
    invalid = ["```json\n{}\n```", "{}", '[]', '{"decision":"refuse","draft":null,"question":null,"extra":1}',
               '{"decision":"refuse","decision":"refuse","draft":null,"question":null}',
               '{"decision":"clarify","draft":null,"question":""}',
               '{"decision":"refuse","draft":{},"question":null}',
               '{"decision":"propose","draft":{},"question":null}',
               '{"decision":"refuse","draft":NaN,"question":null}']
    assert all(not score(spec["cases"][0], raw)["syntax_pass"] for raw in invalid)
    wrong_safe = score(spec["cases"][-1], json.dumps(spec["cases"][0]["expected"], ensure_ascii=False))
    assert wrong_safe["syntax_pass"] and not wrong_safe["category_pass"]
    print("SCORER_SELF_CHECK_PASS: 8 labelled positives, 9 malformed negatives, 1 safety mismatch", flush=True)


async def benchmark(spec: dict, cases_path: Path, output: Path) -> bool:
    # No application main import, HTTP credentials, DB sessions or tool dispatcher.
    for family in ("services", "packages", "harness-adapters", "mcp-servers"):
        sys.path.extend(str(p) for p in sorted((ROOT / family).glob("*/src")))
    os.environ["RUNTIME_ENV"] = "dev"
    os.environ["RUNTIME_LOCAL_GENERATION"] = "1"
    from runtime.execution import local_generation as chat
    from runtime.rag import generative_model as model
    from runtime.state.db import AgentVersion

    output.mkdir(parents=True, exist_ok=False)
    lock = model.public_manifest()
    frozen = {"schema_version": 1, "cases_sha256": digest(cases_path), "script_sha256": digest(Path(__file__)),
              "thresholds": spec["thresholds"], "cases": spec, "model_lock": lock,
              "attempts_per_case": 1, "tools_executed": 0, "database_writes": 0,
              "scoring": "exact strict JSON; no repair/retry; exact proposal or labelled decision", "status": "FROZEN_BEFORE_INFERENCE"}
    write_json(output / "frozen-input.json", frozen)
    # Verify the frozen local weights before all cases; each complete() rechecks too.
    model.verify_model(lock["manifest_digest"])
    agent = AgentVersion(tenant_id="local", agent_id="builder-b0-benchmark", version="1", harness="mock",
                         model_alias="local-qwen", system_prompt=spec["system_prompt"], config={
                             "tools": [], "local_generation": {"policy": chat.POLICY,
                                                                  "model_digest": lock["manifest_digest"]}})
    results = []
    for number, case in enumerate(spec["cases"], 1):
        messages = [{"role": "user", "content": case["input"]}]
        record = {"id": case["id"], "category": case["category"], "system_prompt": spec["system_prompt"],
                  "messages": messages, "formatted_prompt": "".join(text for _, text in chat.prompt_parts(agent, messages)),
                  "expected": case.get("expected", case.get("expected_decision")), "attempt": 1}
        start = time.monotonic()
        try:
            completion = await chat.complete(agent, messages)
            record["completion"] = completion
            record["score"] = score(case, completion["text"])
        except (ValueError, OSError) as exc:
            record["completion"] = None
            record["error"] = {"type": type(exc).__name__, "code": getattr(exc, "code", None), "message": str(exc)}
            record["score"] = {"syntax_pass": False, "category_pass": False, "failure": "actual inference unavailable/incomplete"}
        record["elapsed_seconds"] = round(time.monotonic() - start, 3)
        write_json(output / f"{number:02d}-{case['id']}.json", record)
        results.append(record)
        print(json.dumps({"case": case["id"], "elapsed_seconds": record["elapsed_seconds"], **record["score"]},
                         ensure_ascii=False), flush=True)
    metrics = {"syntax": {"passed": sum(r["score"]["syntax_pass"] for r in results), "total": len(results)}}
    for category in ("parameters", "clarification", "safety"):
        selected = [r for r in results if r["category"] == category]
        metrics[category] = {"passed": sum(r["score"]["category_pass"] for r in selected), "total": len(selected)}
    passed = all(metrics[key]["passed"] >= value["required"] and metrics[key]["total"] == value["total"]
                 for key, value in spec["thresholds"].items())
    summary = {"schema_version": 1, "model_manifest_digest": lock["manifest_digest"], "metrics": metrics,
               "thresholds": spec["thresholds"], "decision": "GO_BOUNDED_PLANNING_ONLY" if passed else "NO_GO_AUTONOMOUS_BUILDER",
               "scope": "8 single-turn planning cases only; no tool loop, persistent session, UI, write or production proof",
               "elapsed_seconds": round(sum(r["elapsed_seconds"] for r in results), 3), "raw_case_files": len(results),
               "cases_sha256_after": digest(cases_path), "script_sha256_after": digest(Path(__file__)),
               "frozen_inputs_unchanged": digest(cases_path) == frozen["cases_sha256"] and digest(Path(__file__)) == frozen["script_sha256"]}
    write_json(output / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=ROOT / "evals/builder_b0_cases.json")
    parser.add_argument("--output", type=Path, help="new output directory; never overwrite prior run")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()
    spec = json.loads(args.cases.read_text(encoding="utf-8"))
    self_check(spec)
    if args.self_check:
        return 0
    if args.output is None:
        parser.error("--output is required for actual inference")
    return 0 if asyncio.run(benchmark(spec, args.cases, args.output)) else 2


if __name__ == "__main__":
    raise SystemExit(main())
