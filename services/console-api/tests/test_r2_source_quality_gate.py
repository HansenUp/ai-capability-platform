"""Source-aware reports cannot dilute unknown cases or alter execution policy."""

from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

import pytest
from test_r2_quality_gate import check, payload

from console_api import quality_gate
from runtime.quality.tool_evidence import RULES


def source_report():
    reference = "quality:" + str(uuid4())
    value = payload(reference)
    value["policy"].update(
        scope=quality_gate.SOURCE_SCOPE,
        source_contracts={
            "tools": deepcopy(RULES),
            "attachments": None,
            "comparison": "exact-final-text-and-bound-source-evidence",
            "unknown": "reject",
        },
        require_all_source_cases_passed=True,
    )
    value["binding"]["policy_digest"] = quality_gate._digest(value["policy"])
    value["evaluation_scope"] = quality_gate.SOURCE_SCOPE
    value["source_evaluation"] = {
        "schema": "local-source-quality-report-v1",
        "source_types": ["tools"],
        "selected_count": 1,
        "verified_count": 1,
        "passed_count": 1,
        "policy_digest": value["binding"]["policy_digest"],
    }
    return value, reference


async def test_runtime_readonly_tool_contract_passes_without_raw_cases(monkeypatch):
    value, reference = source_report()
    result = await check(monkeypatch, value, reference)
    assert result["status"] == "passed" and result["sample_details"] is None


@pytest.mark.parametrize(
    "mutation",
    [
        "no_summary",
        "wrong_scope",
        "unknown_case",
        "boolean_count",
        "denominator",
        "policy_hash",
        "wrong_source_type",
        "allow_unknown",
        "write_tool",
        "no_all_cases",
        "extra_contract",
        "role_inference",
    ],
)
async def test_source_contract_or_incomplete_summary_never_passes(monkeypatch, mutation):
    value, reference = source_report()
    summary = value["source_evaluation"]
    if mutation == "no_summary":
        del value["source_evaluation"]
    elif mutation == "wrong_scope":
        value["evaluation_scope"] = "model-free-public-exact-text"
    elif mutation == "unknown_case":
        summary["verified_count"] = 0
    elif mutation == "boolean_count":
        summary["passed_count"] = True
    elif mutation == "denominator":
        summary["selected_count"] = 2
    elif mutation == "policy_hash":
        summary["policy_digest"] = "0" * 64
    elif mutation == "wrong_source_type":
        summary["source_types"] = ["attachments"]
    elif mutation == "allow_unknown":
        value["policy"]["source_contracts"]["unknown"] = "allow"
    elif mutation == "write_tool":
        value["policy"]["source_contracts"]["tools"]["tools"] = ["ticket.close_batch"]
    elif mutation == "no_all_cases":
        value["policy"]["require_all_source_cases_passed"] = False
    elif mutation == "extra_contract":
        value["policy"]["source_contracts"]["fallback"] = True
    else:
        value["policy"]["source_contracts"]["tools"]["service_owner_acl"] = "infer-roles"
    # Even a correctly rehashed policy must obey the fixed, supported contract.
    value["binding"]["policy_digest"] = quality_gate._digest(value["policy"])
    if mutation != "policy_hash":
        summary["policy_digest"] = value["binding"]["policy_digest"]
    result = await check(monkeypatch, value, reference)
    assert result["status"] != "passed"
