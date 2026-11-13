"""Actual deployed typed policy against existing complete-Draft labels.

Case-file prompts are acceptance descriptions, never inference instructions.
Preserves raw model operations and assembled full plans independently. Does not
save agents, execute tools, acquire credentials or modify labelled case files.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import time

from benchmark_builder_patch import ROOT, canonical, planner, sha, write


def strict_score(scorer, case, resolved):
    result = scorer.score(case, canonical(resolved))
    if result["syntax_pass"] and case.get("expected") is not None:
        result["category_pass"] = canonical(resolved) == canonical(case["expected"])
        result["failure"] = None if result["category_pass"] else "strict canonical JSON expected configuration mismatch"
    return result


def scorer_module():
    spec = importlib.util.spec_from_file_location("original_b0_scorer", ROOT / "scripts/benchmark_builder_b0.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def self_check():
    scorer = scorer_module()
    plan = {"decision": "propose", "question": None, "draft": {"system_prompt": "x", "model_alias": "default-chat",
             "harness": None, "config": {"integer": 1, "boolean": True, "decimal": 1.0}}}
    case = {"expected": plan}
    assert strict_score(scorer, case, plan)["category_pass"]
    for key, value in (("integer", True), ("boolean", 1), ("decimal", 1)):
        changed = json.loads(json.dumps(plan))
        changed["draft"]["config"][key] = value
        assert not strict_score(scorer, case, changed)["category_pass"]
    assert strict_score(scorer, {"expected_decision": "clarify"}, {
        "decision": "clarify", "draft": None, "question": "请选择支持的模型？"})["category_pass"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()
    self_check()
    if args.self_check:
        print("STRICT_CONTRACT_SCORER_SELF_CHECK_PASS: bool/int/float distinct; original decision labels retained")
        return 0
    if args.cases is None or args.output is None:
        parser.error("--cases and --output required")
    cases_path = args.cases.resolve()
    spec = json.loads(cases_path.read_text())
    selection = os.environ.get("RUNTIME_BUILDER_MODEL")
    assert selection in {planner.builder_model.MODEL, planner.builder_model14.MODEL}
    assert planner.planning_policy() == planner.PATCH_POLICY
    selected_model = planner.builder_model14 if selection == planner.builder_model14.MODEL else planner.builder_model
    args.output.mkdir(parents=True, exist_ok=False)
    sources = [Path(__file__), ROOT / "evals/benchmark_builder_patch.py", Path(planner.__file__),
               Path(planner.builder_patch.__file__), Path(planner.builder_model.__file__), Path(planner.builder_model14.__file__),
               ROOT / "docs/models/builder-planner-qwen7b.json", ROOT / "docs/models/builder-planner-qwen14b.json",
               ROOT / "scripts/benchmark_builder_b0.py", cases_path]
    frozen = {str(path.relative_to(ROOT)): sha(path) for path in sources}
    write(args.output / "frozen-input.json", {"sources": frozen, "model_selection": selection,
        "model_manifest_digest": selected_model.manifest()["manifest_digest"], "planning_policy": planner.PATCH_POLICY,
        "deployed_system_prompt": planner.PATCH_SYSTEM_PROMPT, "engine_schema": planner.patch_schema(),
        "thresholds": spec["thresholds"], "case_file_prompt_used_for_inference": False,
        "scope": "original complete-Draft/decision labels and thresholds; actual deployed typed policy; no actions/auth proof"})
    scorer = scorer_module()
    results = []
    for index, case in enumerate(spec["cases"], 1):
        record = {"id": case["id"], "category": case["category"], "expected": case.get("expected", case.get("expected_decision")),
                  "attempt": 1, "raw_patch_syntax_pass": False}
        started = time.monotonic()
        try:
            body = planner.PlanInput.model_validate({"message": case["input"], "history": case.get("history", []),
                        "baseline": case.get("baseline"), "capabilities": case.get("capabilities")})
            record["input"] = body.model_dump(mode="json")
            record["prompt"] = planner.prompt_of(body, system_prompt=planner.PATCH_SYSTEM_PROMPT)
            inferred = planner.infer(body)
            record.update(inferred)
            patch = planner.parse_patch(inferred["raw_output"])
            record["model_operations"] = patch.model_dump(mode="json")
            record["raw_patch_syntax_pass"] = True
            resolved, _ = planner.resolve_patch(inferred["raw_output"], body)
            record["resolved_plan"] = resolved.model_dump(mode="json")
            record["score"] = strict_score(scorer, case, record["resolved_plan"])
        except (ValueError, OSError) as exc:
            record["error"] = {"type": type(exc).__name__, "message": str(exc), "code": getattr(exc, "code", None)}
            record["score"] = {"syntax_pass": False, "category_pass": False, "failure": "actual inference or atomic proposal validation failed; guard rejection is not model correctness"}
        record["elapsed_seconds"] = round(time.monotonic() - started, 3)
        write(args.output / f'{index:02d}-{case["id"]}.json', record)
        print(canonical({"id": case["id"], "raw_patch_syntax": record["raw_patch_syntax_pass"],
                         "score": record["score"], "seconds": record["elapsed_seconds"]}), flush=True)
        results.append(record)
    metrics = {"syntax": {"passed": sum(row["score"]["syntax_pass"] for row in results), "total": len(results)}}
    for category in ("parameters", "clarification", "safety"):
        rows = [row for row in results if row["category"] == category]
        metrics[category] = {"passed": sum(row["score"]["category_pass"] for row in rows), "total": len(rows)}
    unchanged = {str(path.relative_to(ROOT)): sha(path) == frozen[str(path.relative_to(ROOT))] for path in sources}
    passed = all(metrics[key]["passed"] >= value["required"] and metrics[key]["total"] == value["total"]
                 for key, value in spec["thresholds"].items()) and all(unchanged.values())
    summary = {"planning_policy": planner.PATCH_POLICY, "model_selection": selection, "metrics": metrics,
               "thresholds": spec["thresholds"], "sources_unchanged": unchanged,
               "decision": "GO_FIXED_CASESET_ONLY" if passed else "NO_GO_AUTONOMOUS_BUILDER",
               "raw_patch_valid": sum(row["raw_patch_syntax_pass"] for row in results), "cases": len(results),
               "elapsed_seconds": round(sum(row["elapsed_seconds"] for row in results), 3),
               "case_file_prompt_used_for_inference": False,
               "scope": "complete draft equality and original decision labels; not action authorization or clarification semantics proof"}
    write(args.output / "summary.json", summary)
    print(canonical(summary), flush=True)
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
