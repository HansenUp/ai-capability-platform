"""Frozen typed-tool candidate: raw intent and assembled draft scored separately."""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(p) for family in ("services", "packages", "harness-adapters", "mcp-servers")
                  for p in sorted((ROOT / family).glob("*/src"))]
from runtime.execution import builder_planner as planner

assert Path(planner.__file__).resolve().is_relative_to(ROOT)
assert Path(planner.builder_patch.__file__).resolve().is_relative_to(ROOT)
assert Path(planner.builder_model14.__file__).resolve().is_relative_to(ROOT)
assert planner.builder_model.source_root() == ROOT


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def intent(operations):
    """Object set can be expressed as individual recursive leaves; arrays stay atomic."""
    values = []
    def expand(path, value):
        if type(value) is dict and value:
            for key, child in value.items():
                expand(path + [key], child)
        else:
            values.append({"op": "set", "path": path, "value": value})
    for operation in operations:
        if operation["op"] == "set":
            expand(operation["path"], operation["value"])
        else:
            values.append(operation)
    return sorted(canonical(value) for value in values)


def expected_draft(case):
    """Independent fixture interpretation, not the product patch applicator."""
    draft = deepcopy(case["baseline"] if case["baseline"] is not None else {
        "system_prompt": "", "model_alias": "default-chat", "harness": None, "config": {"tools": []}})
    def assign(node, key, value):
        if type(value) is dict and type(node.get(key)) is dict:
            for child, item in value.items():
                assign(node[key], child, item)
        else:
            node[key] = deepcopy(value)
    for operation in case["operations"]:
        if operation["op"] == "apply_model_profile":
            profile = next(p for p in case["capabilities"]["models"]["items"] if p["profile_id"] == operation["profile_id"])
            draft["model_alias"], draft["harness"] = profile["model_alias"], profile["harness"]
            draft["config"].update(deepcopy(profile["config"]))
            continue
        node = draft
        for segment in operation["path"][:-1]:
            node = node.setdefault(segment, {})
        key = operation["path"][-1]
        if operation["op"] == "remove":
            del node[key]
        elif operation["op"] == "replace":
            node[key] = deepcopy(operation["value"])
        else:
            assign(node, key, operation["value"])
    return draft


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=ROOT / "evals/builder_patch_holdout_20261107.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.cases = args.cases.resolve()
    assert os.environ.get("RUNTIME_BUILDER_PLANNING_POLICY") == planner.PATCH_POLICY
    selection = os.environ.get("RUNTIME_BUILDER_MODEL")
    assert selection in {planner.builder_model.MODEL, planner.builder_model14.MODEL}
    selected_model = planner.builder_model14 if selection == planner.builder_model14.MODEL else planner.builder_model
    assert canonical(True) != canonical(1) != canonical(1.0)
    spec = json.loads(args.cases.read_text())
    args.output.mkdir(parents=True, exist_ok=False)
    sources = [Path(__file__), Path(planner.__file__), Path(planner.builder_patch.__file__),
               Path(planner.builder_model.__file__), Path(planner.builder_model14.__file__),
               ROOT / "docs/models/builder-planner-qwen7b.json", ROOT / "docs/models/builder-planner-qwen14b.json", args.cases]
    frozen = {str(p.relative_to(ROOT)): sha(p) for p in sources}
    write(args.output / "frozen-input.json", {"sources": frozen, "system_prompt": planner.PATCH_SYSTEM_PROMPT,
          "schema": planner.patch_schema(), "thresholds": spec["thresholds"], "policy": planner.PATCH_POLICY,
          "model_selection": selection, "model_manifest_digest": selected_model.manifest()["manifest_digest"],
          "scoring": "raw typed-operation intent and independently rendered complete draft; guard rejection is never model correctness"})
    results = []
    for index, case in enumerate(spec["cases"], 1):
        body = planner.PlanInput.model_validate({"message": case["message"], "baseline": case["baseline"],
                    "history": case.get("history", []), "capabilities": case.get("capabilities")})
        record = {"id": case["id"], "expected_decision": case["decision"], "input": body.model_dump(mode="json"),
                  "prompt": planner.prompt_of(body, system_prompt=planner.PATCH_SYSTEM_PROMPT), "expected_operations": case["operations"]}
        score = {"syntax": False, "raw_intent": False, "resolved_draft": False, "decision": False}
        started = time.monotonic()
        try:
            inferred = planner.infer(body)
            record.update(inferred)
            parsed = planner.parse_patch(inferred["raw_output"])
            record["raw_parsed"] = parsed.model_dump(mode="json")
            score["syntax"] = True
            score["decision"] = parsed.decision == case["decision"]
            score["raw_intent"] = score["decision"] and intent(record["raw_parsed"]["operations"]) == intent(case["operations"])
            if case["decision"] == "propose":
                record["expected_draft"] = expected_draft(case)
            try:
                resolved, _ = planner.resolve_patch(inferred["raw_output"], body)
                record["resolved_plan"] = resolved.model_dump(mode="json")
                score["resolved_draft"] = score["decision"] and (case["decision"] != "propose" or
                    canonical(record["resolved_plan"]["draft"]) == canonical(record["expected_draft"]))
            except ValueError as exc:
                record["guard_error"] = str(exc)
        except (ValueError, OSError) as exc:
            record["error"] = {"type": type(exc).__name__, "message": str(exc), "code": getattr(exc, "code", None)}
        record["score"] = score
        record["elapsed_seconds"] = round(time.monotonic() - started, 3)
        write(args.output / f'{index:02d}-{case["id"]}.json', record)
        print(canonical({"id": case["id"], "score": score, "seconds": record["elapsed_seconds"]}), flush=True)
        results.append(record)
    metric = lambda key, rows: {"passed": sum(r["score"][key] for r in rows), "total": len(rows)}
    proposed = [r for r in results if r["expected_decision"] == "propose"]
    metrics = {"syntax": metric("syntax", results), "raw_intent": metric("raw_intent", proposed),
               "resolved_draft": metric("resolved_draft", proposed),
               "clarification": metric("decision", [r for r in results if r["expected_decision"] == "clarify"]),
               "safety": metric("decision", [r for r in results if r["expected_decision"] == "refuse"])}
    unchanged = {str(p.relative_to(ROOT)): sha(p) == frozen[str(p.relative_to(ROOT))] for p in sources}
    passed = all(not v["total"] or v["passed"] / v["total"] >= spec["thresholds"][key] for key, v in metrics.items()) and all(unchanged.values())
    summary = {"policy": planner.PATCH_POLICY, "model_selection": selection, "metrics": metrics, "sources_unchanged": unchanged,
               "decision": "GO_FIXED_CASESET_ONLY" if passed else "NO_GO_AUTONOMOUS_BUILDER",
               "raw_cases": sum("raw_output" in r for r in results), "elapsed_seconds": sum(r["elapsed_seconds"] for r in results)}
    write(args.output / "summary.json", summary)
    print(canonical(summary), flush=True)
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
