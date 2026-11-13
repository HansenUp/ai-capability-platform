"""Bounded source-isolated semantic-save regression, cold migration and builds.

This explicit test scope is separate from the historical full R2 core suite.
It never runs native models or consumes an independent product scenario.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import verify_r2_candidate as candidate

TESTS = (
    "packages/contract/tests/test_builder_human_sources_v1.py",
    "packages/contract/tests/test_builder_semantic_extract_v1.py",
    "packages/contract/tests/test_builder_semantic_extract_v2.py",
    "packages/contract/tests/test_builder_semantic_extract_v3.py",
    "packages/contract/tests/test_builder_semantic_extract_v4.py",
    "packages/contract/tests/test_builder_semantic_placement_v1.py",
    "services/runtime/tests/test_external_validation_v1.py",
    "services/runtime/tests/test_builder_semantic_validation_api.py",
    "services/console-api/tests/test_builder_semantic_service_v1.py",
    "services/console-api/tests/test_builder_semantic_preview_v1.py",
    "services/console-api/tests/test_builder_sessions.py",
    "services/console-api/tests/test_builder_multiturn_confirm_v1.py",
    "services/console-api/tests/test_builder_conversation.py",
    "scripts/tests/test_local_validation_env.py",
    "scripts/tests/test_builder_semantic_owner_preflight.py",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--dependencies-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output-report", type=Path, required=True)
    args = parser.parse_args()
    manifest = candidate.load_manifest(args.manifest)
    tool_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if manifest["files"].get("scripts/verify_semantic_save_candidate.py") != tool_hash:
        raise ValueError("Semantic scope driver must match the frozen candidate")
    candidate.CORE_TESTS = TESTS
    args.skip_build = args.core_only = args.verify_only = False
    result = candidate.verify(args)
    result.update(explicit_test_scope="semantic-save and affected source guards; not full historical R2",
                  semantic_scope_driver_sha256=tool_hash, product_scenarios_consumed=0,
                  selected_test_files=list(TESTS))
    args.output_report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("status", "temporary_resources_removed", "explicit_test_scope")}))
    raise SystemExit(0 if result["status"] == "PASS" else 1)


if __name__ == "__main__":
    main()
