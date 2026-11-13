"""One actual native CPU completion; compatibility/latency only, not quality GO."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import time

from benchmark_builder_patch import ROOT, canonical, planner, sha, write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    selection = os.environ.get("RUNTIME_BUILDER_MODEL")
    assert selection in {planner.builder_model.MODEL, planner.builder_model14.MODEL}
    assert planner.planning_policy() == planner.PATCH_POLICY
    adapter = planner.builder_model14 if selection == planner.builder_model14.MODEL else planner.builder_model
    manifest = adapter.manifest()
    body = planner.PlanInput(message="新建Agent，人设逐字使用：你好。")
    sources = [Path(__file__), Path(planner.__file__), Path(planner.builder_patch.__file__), Path(adapter.__file__),
               ROOT / "docs/models/builder-planner-qwen14b.json", ROOT / "docs/models/builder-planner-qwen7b.json"]
    frozen = {str(path.relative_to(ROOT)): sha(path) for path in sources}
    args.output.mkdir(parents=True, exist_ok=False)
    write(args.output / "frozen-input.json", {"sources": frozen, "model_selection": selection,
        "manifest_digest": manifest["manifest_digest"], "parameters": manifest["parameters"],
        "planning_policy": planner.PATCH_POLICY, "input": body.model_dump(mode="json"),
        "prompt": planner.prompt_of(body, system_prompt=planner.PATCH_SYSTEM_PROMPT),
        "engine_schema_text": planner.sampling_schema_text(planner.patch_schema()),
        "started_utc": datetime.now(timezone.utc).isoformat(), "attempts": 1,
        "scope": "single CPU compatibility smoke; seen literal, no quality/generalization/authorization proof"})
    started = time.monotonic()
    record = {"model_selection": selection, "scope": "CPU compatibility and elapsed time only"}
    try:
        result = planner.infer(body)
        record.update(result)
        record["status"] = "CPU_INFERENCE_COMPLETED_NOT_QUALITY_GO"
        try:
            plan, operations = planner.resolve_patch(result["raw_output"], body)
            record["model_operations"] = operations
            record["resolved_plan"] = plan.model_dump(mode="json")
            record["literal_draft_matches"] = canonical(record["resolved_plan"]) == canonical({"decision": "propose", "question": None,
                "draft": {"system_prompt": "你好。", "model_alias": "default-chat", "harness": None, "config": {"tools": []}}})
        except ValueError as exc:
            record["proposal_validation_error"] = str(exc)
    except (ValueError, OSError) as exc:
        record["status"] = "CPU_SMOKE_FAILED"
        record["error"] = {"type": type(exc).__name__, "code": getattr(exc, "code", None), "message": str(exc)}
    record["elapsed_seconds"] = round(time.monotonic() - started, 3)
    record["sources_unchanged"] = {str(path.relative_to(ROOT)): sha(path) == frozen[str(path.relative_to(ROOT))] for path in sources}
    write(args.output / "result.json", record)
    print(canonical(record), flush=True)
    return 0 if record["status"] == "CPU_INFERENCE_COMPLETED_NOT_QUALITY_GO" and all(record["sources_unchanged"].values()) else 2


if __name__ == "__main__":
    raise SystemExit(main())
