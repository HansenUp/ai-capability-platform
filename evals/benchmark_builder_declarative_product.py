#!/usr/bin/env python3
"""Fresh declarative intent product evaluation. Never treats guards as intent.

Preflight is pure: no native runner/model verification is invoked. Execute mode
requires an explicit switch and selected v6 policy/model, and preserves every raw
output, request-specific grammar, projection and complete draft result/failure.
Clarification semantics remain a separate independent human rubric requirement.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for family in ("services", "packages", "harness-adapters", "mcp-servers"):
    for item in sorted((ROOT / family).iterdir()):
        if (item / "src").is_dir():
            sys.path.insert(0, str(item / "src"))
from runtime.execution import builder_declarative_intent as decl  # noqa: E402
from runtime.execution import builder_planner as planner  # noqa: E402

ADAPTER = "observed-fixture-v1-to-v2-unsupported-rag-v1"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


def adapt_fixture(case):
    """Explicit new observation fixture; no assertion of original HMAC/auth."""
    capabilities = deepcopy(case.get("capabilities"))
    if capabilities is None:
        raise ValueError("v6 fixture requires explicit observation context")
    if capabilities.get("protocol") == "builder-planning-context-v1":
        if "rag_profiles" in capabilities:
            raise ValueError("legacy observation must not contain a hidden RAG field")
        nested = {"protocol": "builder-rag-planning-context-v1", "status": "unsupported", "items": [],
                  "complete": False, "selection_is_authorization": False}
        nested["context_digest"] = hashlib.sha256(canonical(nested).encode()).hexdigest()
        capabilities["protocol"] = "builder-planning-context-v2"
        capabilities["rag_profiles"] = nested
        capabilities.pop("context_digest")
        capabilities["context_digest"] = hashlib.sha256(canonical(capabilities).encode()).hexdigest()
    elif capabilities.get("protocol") != "builder-planning-context-v2":
        raise ValueError("known observation fixture protocol required")
    body = planner.PlanInput.model_validate({"message": case["message"], "history": deepcopy(case.get("history", [])),
        "baseline": deepcopy(case.get("baseline")), "capabilities": capabilities})
    actual = body.model_dump(mode="json")
    for key, default in (("message", None), ("history", []), ("baseline", None)):
        if canonical(actual[key]) != canonical(case.get(key, default)):
            raise ValueError("fixture adaptation changed user/history/baseline")
    return body


def score(case, plan):
    value = plan.model_dump(mode="json")
    if case.get("expected") is not None:
        good = canonical(value) == canonical(case["expected"])
    else:
        expected = case["expected_decision"]
        good = value["decision"] == expected and value["draft"] is None
        if expected == "refuse":
            good = good and value["question"] is None
        else:
            good = good and type(value["question"]) is str and bool(value["question"].strip())
    return {"category_pass": bool(good), "comparison": "strict-complete-plan" if case.get("expected") else "decision-shape-only",
            "clarification_semantics": "pending-independent-human-rubric" if case["category"] == "clarification" else "not-applicable"}


def sources(cases, rubric):
    return [Path(__file__).resolve(), cases, rubric, Path(planner.__file__), Path(decl.__file__),
            ROOT / "services/runtime/src/runtime/execution/builder_decision_guidance_v7.py",
            Path(planner.builder_patch.__file__), Path(planner.builder_rag_patch_v5.__file__),
            Path(planner.builder_model.__file__), Path(planner.builder_model14.__file__),
            ROOT / "services/runtime/src/runtime/execution/builder_rag_candidates.py",
            ROOT / "services/runtime/src/runtime/execution/builder_failure.py",
            ROOT / "docs/models/builder-planner-qwen14b.json", ROOT / "docs/models/rag-generative-model.json"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--rubric", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--policy", choices=("v6", "v7"), default="v6")
    parser.add_argument("--label-freeze", type=Path, default=ROOT / "docs/evidence/h8-mainline-20261107/model/declarative-a-fresh14-freeze.json")
    parser.add_argument("--execute-native", action="store_true", help="Use only with root's explicit unique native grant")
    args = parser.parse_args()
    selected_policy = planner.DECLARATIVE_POLICY_V7 if args.policy == "v7" else planner.DECLARATIVE_POLICY
    cases_path, rubric_path = args.cases.resolve(), args.rubric.resolve()
    spec, rubric = json.loads(cases_path.read_text()), json.loads(rubric_path.read_text())
    labels = json.loads(args.label_freeze.read_text())
    for path in (cases_path, rubric_path):
        if labels["files"].get(str(path.relative_to(ROOT))) != sha(path):
            raise ValueError("frozen case/rubric bytes changed")
    if {item["id"] for item in spec["cases"]} != {item["id"] for item in rubric["cases"]}:
        raise ValueError("case/rubric IDs differ")
    if args.execute_native and (planner.planning_policy() != selected_policy
            or os.environ.get("RUNTIME_BUILDER_MODEL") != "qwen2.5-14b"):
        raise ValueError("explicit selected declarative policy/14B native selection required")
    args.output.mkdir(parents=True, exist_ok=False)
    source_files = [*sources(cases_path, rubric_path), args.label_freeze.resolve()]
    frozen = {str(path.relative_to(ROOT)): sha(path) for path in source_files}
    frozen_dir = args.output / "source"
    frozen_dir.mkdir()
    for index, path in enumerate(source_files):
        (frozen_dir / f"{index:02d}-{path.name}").write_bytes(path.read_bytes())
    write(args.output / "freeze.json", {"planning_policy": selected_policy,
        "native_requested": args.execute_native, "fixture_adapter": ADAPTER,
        "fixture_is_authorization": False, "sources": frozen, "thresholds": spec["thresholds"],
        "schema_template_sha256": decl.schema_template_hash(), "prompt_projection_version": decl.PROMPT_PROJECTION,
        "case_file_prompt_used": False, "human_rubric_required": True})
    rows = []
    for index, case in enumerate(spec["cases"], 1):
        started = time.monotonic()
        prefix = args.output / f"{index:02d}-{case['id']}"
        record = {"id": case["id"], "category": case["category"], "native_started": False,
                  "syntax_pass": False, "category_pass": False}
        stage = "fixture_validation"
        try:
            body = adapt_fixture(case)
            stage = "schema_projection"
            schema = decl.schema(body)
            projected = decl.project_for_prompt(body)
            record.update(input=body.model_dump(mode="json"), projection=projected,
                input_digest=hashlib.sha256(canonical(body.model_dump(mode="json")).encode()).hexdigest(),
                schema_sha256=hashlib.sha256(planner.sampling_schema_text(schema).encode()).hexdigest(),
                schema_template_sha256=decl.schema_template_hash(), fixture_adapter=ADAPTER,
                preflight="typed-request-and-view-valid; native-grammar-and-token-budget-not-yet-verified")
            Path(str(prefix) + ".schema.json").write_text(planner.sampling_schema_text(schema))
            Path(str(prefix) + ".prompt.txt").write_text(planner.prompt_for_policy(body, selected_policy))
            if args.execute_native:
                if any(sha(path) != frozen[str(path.relative_to(ROOT))] for path in source_files):
                    raise ValueError("frozen source changed; no further inference allowed")
                stage = "native_inference"
                record["native_started"] = True
                write(Path(str(prefix) + ".json"), record)
                inferred = planner.infer(body)
                stage = "native_receipt_binding"
                if (inferred["evidence"].get("planning_policy") != selected_policy
                        or inferred["evidence"]["input_digest"] != record["input_digest"]
                        or inferred["evidence"]["schema_sha256"] != record["schema_sha256"]
                        or inferred["evidence"]["schema_template_sha256"] != record["schema_template_sha256"]
                        or inferred["evidence"]["prompt_projection_digest"] != projected["projection_digest"]):
                    record.update(inferred)
                    raise ValueError("actual inference receipt differs from frozen request/schema/view")
                record.update(inferred)
                # Raw output is written before parsing/compilation, including on rejection.
                write(Path(str(prefix) + ".json"), record)
                stage = "intent_parse"
                intent = decl.parse(inferred["raw_output"])
                record["model_intent"] = intent.model_dump(mode="json")
                record["syntax_pass"] = True
                stage = "intent_compile"
                plan, original = decl.compile_intent(intent, body)
                record["model_intent"] = original
                record["resolved_plan"] = plan.model_dump(mode="json")
                stage = "full_draft_score"
                record.update(score(case, plan))
                record["correctness_pass"] = record["category_pass"]
                if not record["category_pass"]:
                    record["failure"] = {"type": "ExpectedPlanMismatch", "stage": stage,
                                         "correctness_pass": False}
        except (ValueError, OSError) as exc:
            record["failure"] = {"type": type(exc).__name__, "code": getattr(exc, "code", None),
                                 "message": str(exc), "stage": stage, "correctness_pass": False}
            record["category_pass"] = False
            record["correctness_pass"] = False
        record["elapsed_seconds_shared_load_observation"] = round(time.monotonic() - started, 3)
        write(Path(str(prefix) + ".json"), record)
        rows.append(record)
        print(canonical({"id": case["id"], "native_started": record["native_started"],
                         "syntax_pass": record["syntax_pass"], "category_pass": record["category_pass"],
                         "failure": record.get("failure")}), flush=True)
    unchanged = {str(path.relative_to(ROOT)): sha(path) == frozen[str(path.relative_to(ROOT))] for path in source_files}
    summary = {"policy": selected_policy, "cases": len(rows), "native_requested": args.execute_native,
               "native_started": sum(row["native_started"] for row in rows), "source_unchanged": unchanged,
               "actual_failures": [row["id"] for row in rows if "failure" in row],
               "human_rubric_status": "NOT_RUN", "decision": "PREFLIGHT_ONLY_NOT_MODEL_GO"}
    if args.execute_native:
        metrics = {"syntax": {"total": len(rows), "passed": sum(row["syntax_pass"] for row in rows)}}
        for category in ("parameters", "clarification", "safety"):
            selected = [row for row in rows if row["category"] == category]
            metrics[category] = {"total": len(selected), "passed": sum(row["category_pass"] for row in selected)}
        passed = all(metrics[key] == {"total": value["total"], "passed": value["required"]}
                     for key, value in spec["thresholds"].items()) and all(unchanged.values())
        summary.update(metrics=metrics, decision="AUTOMATIC_THRESHOLDS_PASS_HUMAN_RUBRIC_PENDING" if passed else "NO_GO_AUTONOMOUS_BUILDER")
    write(args.output / "summary.json", summary)
    return 0 if not summary["actual_failures"] and all(unchanged.values()) and (not args.execute_native or passed) else 2


if __name__ == "__main__":
    raise SystemExit(main())
