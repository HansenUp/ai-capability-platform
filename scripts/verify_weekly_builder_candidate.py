"""Bounded source-isolated semantic-save regression, cold migration and builds.

This explicit test scope is separate from the historical full R2 core suite.
It never runs native models or consumes an independent product scenario.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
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


TESTS = (
    *TESTS,
    "packages/contract/tests/test_builder_semantic_extract_v5_independent_c.py",
    "packages/contract/tests/test_builder_semantic_extract_v6_independent_c.py",
    "packages/contract/tests/test_builder_semantic_extract_v7_independent_c.py",
    "packages/contract/tests/test_builder_semantic_extract_v8_independent_c.py",
    "packages/contract/tests/test_builder_semantic_extract_v9_independent_c.py",
    "services/runtime/tests/test_builder_semantic_runtime_bridge_v5_independent_c.py",
    "services/runtime/tests/test_external_validation_tool_choice_b.py",
    "services/runtime/tests/test_builder_semantic_admission_b.py",
    "services/runtime/tests/test_builder_semantic_model_version_b.py",
    "services/runtime/tests/test_builder_confirmation_result_v1.py",
    "services/console-api/tests/test_builder_semantic_bridge_v5_independent_c.py",
    "services/console-api/tests/test_builder_semantic_v5_service_integration.py",
    "services/console-api/tests/test_builder_semantic_start_b.py",
    "services/console-api/tests/test_builder_startup_pin_cas_b.py",
    "services/console-api/tests/test_builder_semantic_consumer_projection_b.py",
    "services/console-api/tests/test_builder_confirmation_observation_v1.py",
    "services/console-api/tests/test_builder_confirmation_bridge_v1.py",
    "services/console-api/tests/test_builder_evaluation_principal_v1.py",
)


TESTS += (
    "scripts/tests/test_weekly_mainline_owner_preflight.py",
    "services/console-api/tests/test_semantic_clarification_mainline_root.py",
    "services/console-api/tests/test_builder_planning_evidence_root.py",
    "services/runtime/tests/test_semantic_clarification_runner_a.py",
    "services/runtime/tests/test_rag_generation_v3.py",
    "services/runtime/tests/test_rag_generation_v3_integration.py",
    "services/runtime/tests/test_rag_generation_v4.py",
    "services/runtime/tests/test_rag_generation_v4_integration.py",
    "services/runtime/tests/test_rag_generation_v4_asset_cache.py",
    "services/runtime/tests/test_local_generation_cli_prompt_b.py",
    "services/runtime/tests/test_local_generation_persona_chain_independent_c.py",
    "services/runtime/tests/test_weekly_target_evidence_b.py",
    "services/runtime/tests/test_r2_quality_report.py",
    "services/runtime/tests/test_r2_quality_provenance.py",
    "services/runtime/tests/test_quality_report_applicability_api.py",
    "services/runtime/tests/test_s5_publish_gate.py",
)



TESTS += (
    "services/runtime/tests/test_rag_faithfulness_v2_b.py",
    "services/runtime/tests/test_rag_faithfulness_v2_r2_b.py",
    "services/runtime/tests/test_rag_scoped_atomic_v3_b.py",
    "services/runtime/tests/test_rag_typed_record_v1_b.py",
    "services/runtime/tests/test_rag_quality_policy47_independent_c.py",
    "services/runtime/tests/test_rag_quality_policy47_r2_independent_c.py",
    "services/runtime/tests/test_rag_scoped_atomic47_independent_c.py",
    "services/runtime/tests/test_rag_typed_record47_independent_c.py",
    "services/runtime/tests/test_rag_quality_v2_wiring_root.py",
    "services/console-api/tests/test_rag_quality_v2_profile_root.py",
    "services/console-api/tests/test_rag_semantic_scopes_root.py",
    "services/console-api/tests/test_builder_exceptions47_independent_c.py",
    "scripts/tests/test_weekly_rag_quality_v2_diagnostic_b.py",
    "scripts/tests/test_weekly_rag_quality_v2_r2_diagnostic_b.py",
    "scripts/tests/test_weekly_rag_scoped_atomic_diagnostic_b.py",
    "scripts/tests/test_weekly_rag_typed_record_diagnostic_b.py",
)

TESTS += (
    "services/runtime/tests/test_builder_tool_compatibility_v1.py",
    "services/runtime/tests/test_builder_tool_section48_independent_c.py",
    "services/console-api/tests/test_builder_tool_compatibility_console_v1.py",
    "services/console-api/tests/test_builder_section48_authorization_independent_c.py",
    "scripts/tests/test_section48_tools_fixture_b.py",
    "scripts/tests/test_section48_owner_preflight_b.py",
)

# Explicit software-only frontend scope. Fixtures live inside the source archive;
# Chrome/live cases and native-model gates are separate original evidence.
NODE_TESTS = tuple("apps/console-web/tests/" + name for name in (
    "section48-draft-recovery-identity-independent-c.test.mjs",
    "tool-compatibility-section48-independent-c.test.mjs",
    "tool-selection.test.mjs",
    "draft-save-recovery.test.mjs",
    "weekly-builder-pending-correction.test.mjs",
    "weekly-builder-rag-policy-handoff.test.mjs",
    "builder-conversation.test.mjs",
    "builder-conversation-start.test.mjs",
    "builder-pending-revision.test.mjs",
    "builder-rag-profiles.test.mjs",
    "rag-agent-flow.test.mjs",
    "rag-generative-agent-flow.test.mjs",
    "rag-knowledge.test.mjs",
    "rag-generative-knowledge.test.mjs",
    "faithfulness-evidence.test.mjs",
    "faithfulness-view.test.mjs",
    "quality-chain.test.mjs",
    "quality-chain-structured-rag.test.mjs",
    "rag-faithfulness-config.test.mjs",
    "builder-release.test.mjs",
    "builder-regression-recovery.test.mjs",
    "section47-release-request-hint-independent-c.test.mjs",
    "section47-release-resource-scope-independent-c.test.mjs",
    "section47-v2-evidence-independent-c.test.mjs",
    "section47-scoped-evidence-independent-c.test.mjs",
    "section47-typed-evidence-independent-c.test.mjs",
    "browser/local-rag-typed-quality-receipt-b.test.mjs",
    "browser/local-rag-quality-v2-receipt-b.test.mjs",
))


def with_isolated_node_tests(original):
    def build_and_test(source, dependencies, env, logs, results):
        original(source, dependencies, env, logs, results)
        node = shutil.which("node", path=env.get("PATH"))
        if node is None:
            raise candidate.CandidateError("existing Node binary unavailable")
        results["node_tests"] = candidate.run_command(
            [node, "--test", *NODE_TESTS], source, env, logs / "node-tests.log", timeout=600
        )
        results["node_tests"]["scope"] = "source-isolated software fixtures; native0; no product scenarios"
    return build_and_test


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--dependencies-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output-report", type=Path, required=True)
    args = parser.parse_args()
    manifest = candidate.load_manifest(args.manifest)
    tool_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if manifest["files"].get("scripts/verify_weekly_builder_candidate.py") != tool_hash:
        raise ValueError("Semantic scope driver must match the frozen candidate")
    for name in (*TESTS, *NODE_TESTS):
        if name not in manifest["files"]:
            raise ValueError(f"Selected test missing from frozen candidate: {name}")
    candidate.CORE_TESTS = TESTS
    candidate.build_all = with_isolated_node_tests(candidate.build_all)
    args.skip_build = args.core_only = args.verify_only = False
    result = candidate.verify(args)
    result.update(
        explicit_test_scope="weekly Builder protocol/bridge/source and affected guards; not full R2 or product admission",
        semantic_scope_driver_sha256=tool_hash,
        product_scenarios_consumed=0,
        selected_test_files=list(TESTS),
        selected_node_test_files=list(NODE_TESTS),
    )
    args.output_report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("status", "temporary_resources_removed", "explicit_test_scope")}))
    raise SystemExit(0 if result["status"] == "PASS" else 1)


if __name__ == "__main__":
    main()
