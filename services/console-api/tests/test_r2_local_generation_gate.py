"""A reference-only local model report requires complete bound fresh execution."""
from __future__ import annotations

from uuid import uuid4

import pytest
from test_r2_quality_gate import check, payload

from console_api import quality_gate


def report():
    reference = "quality:" + str(uuid4())
    value = payload(reference)
    value["policy"].update(
        scope=quality_gate.LOCAL_GENERATION_SCOPE,
        local_generation={"policy": "locked-local-chat-v1", "model_digest": "a" * 64,
                          "comparison": "exact-final-text-and-bound-fresh-inference", "unknown": "reject",
                          "semantic_claim": "reference-consistency-only-not-factual-correctness"},
        require_all_local_generation_cases_passed=True,
    )
    value["binding"]["policy_digest"] = quality_gate._digest(value["policy"])
    value["evaluation_scope"] = quality_gate.LOCAL_GENERATION_SCOPE
    value["local_generation_evaluation"] = {
        "schema": "local-standalone-generation-report-v1", "selected_count": 1,
        "verified_count": 1, "passed_count": 1, "policy_digest": value["binding"]["policy_digest"],
    }
    return value, reference


async def test_current_reference_only_report_passes(monkeypatch):
    value, reference = report()
    assert (await check(monkeypatch, value, reference))["status"] == "passed"


@pytest.mark.parametrize("mutation", ["no_summary", "unknown", "bool_count", "no_all", "weak_comparison", "truth_claim",
                                       "bad_model", "extra_rule", "bad_hash", "wrong_scope"])
async def test_forged_or_incomplete_local_generation_summary_blocks(monkeypatch, mutation):
    value, reference = report()
    rules = value["policy"]["local_generation"]
    summary = value["local_generation_evaluation"]
    if mutation == "no_summary":
        del value["local_generation_evaluation"]
    elif mutation == "unknown":
        summary["verified_count"] = 0
    elif mutation == "bool_count":
        summary["passed_count"] = True
    elif mutation == "no_all":
        value["policy"]["require_all_local_generation_cases_passed"] = False
    elif mutation == "weak_comparison":
        rules["comparison"] = "any-output"
    elif mutation == "truth_claim":
        rules["semantic_claim"] = "factual-correctness"
    elif mutation == "bad_model":
        rules["model_digest"] = "missing"
    elif mutation == "extra_rule":
        rules["fallback"] = "echo"
    elif mutation == "wrong_scope":
        value["evaluation_scope"] = "model-free-public-exact-text"
    value["binding"]["policy_digest"] = quality_gate._digest(value["policy"])
    summary["policy_digest"] = "0" * 64 if mutation == "bad_hash" else value["binding"]["policy_digest"]
    assert (await check(monkeypatch, value, reference))["status"] != "passed"
