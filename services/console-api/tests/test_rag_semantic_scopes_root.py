"""Management aggregates must preserve distinct whole-claim versus record scope."""
from copy import deepcopy

import pytest
from test_r2_quality_gate import check
from test_r2_rag_faithfulness_gate import strict_report

from console_api import quality_gate as gate


def report(version):
    ref, value = strict_report()
    semantic = value["policy"]["faithfulness"]
    if version in {"record", "typed"}:
        semantic.update(version="cited-scoped-atomic-nli-v1", schema="local-rag-scoped-atomic-evaluation-v1")
        semantic["policy_revision"] = 1
        semantic["rules"].update(
            mode="structure-before-scores;header-requires-complete-scope-proof;no-invalid-header-fallback",
            inference="original-fact-line-to-original-contiguous-predicate-span-no-rewrite-no-subject-insertion",
            whole_claim="all-original-candidates-audit-only-in-structured-mode")
        semantic["bounds"] = {"max_structured_claims": 1, "max_structured_cited_sources": 1}
        scope = gate.RECORD_SCOPE
        if version == "typed":
            semantic.update(version="typed-record-canonical-nli-v1", schema="local-rag-typed-record-nli-evaluation-v1")
            semantic["rules"].update(
                inference="source-fields-only-fixed-S的R是V。-derived-premise-to-complete-semantic-claim",
                whole_claim="all-original-whole-and-atom-candidates-audit-only-in-structured-mode",
                canonical_template="subject-possessive-relation-copula-source-value-stop-v1",
                canonical_origins="every-output-codepoint-source-field-span-or-fixed-policy-grammar;never-answer-values")
            scope = gate.TYPED_SCOPE
    else:
        semantic.update(version="cited-claims-nli-v2", schema="local-rag-faithfulness-evaluation-v2")
        if version == "r2":
            semantic["policy_revision"] = 2
        scope = gate.SEMANTIC_SCOPE
    semantic["policy_digest"] = gate._digest({k: v for k, v in semantic.items() if k != "policy_digest"})
    value["evaluation_scope"] = value["policy"]["scope"] = scope
    value["quality_evaluation"]["policy"] = deepcopy(semantic)
    value["binding"]["policy_digest"] = gate._digest(value["policy"])
    return ref, value


@pytest.mark.parametrize("version", ["r1", "r2", "record", "typed"])
async def test_explicit_current_semantic_scope_supported_without_lowered_scores(monkeypatch, version):
    ref, value = report(version)
    assert (await check(monkeypatch, value, ref))["status"] == "passed"


@pytest.mark.parametrize("mutation", ["old_scope", "unknown", "low_entailment", "lowered_threshold", "wrong_policy",
                                      "missing_revision", "score_selected_mode"])
async def test_record_summary_does_not_masquerade_as_whole_nli_or_allow_unknown(monkeypatch, mutation):
    ref, value = report("record")
    if mutation == "old_scope":
        value["evaluation_scope"] = value["policy"]["scope"] = gate.SEMANTIC_SCOPE
    elif mutation == "unknown":
        value["quality_evaluation"]["passed_count"] = 0
    elif mutation == "low_entailment":
        value["quality_evaluation"]["minimum_scores"]["semantic_equivalence"] = .79
    elif mutation == "lowered_threshold":
        value["policy"]["faithfulness"]["thresholds"]["entailment_min"] = .79
    elif mutation == "missing_revision":
        value["policy"]["faithfulness"].pop("policy_revision")
    elif mutation == "score_selected_mode":
        value["policy"]["faithfulness"]["rules"]["mode"] = "pick-highest-score"
    else:
        value["quality_evaluation"]["policy"]["version"] = "cited-claims-nli-v1"
    if mutation in {"missing_revision", "score_selected_mode", "lowered_threshold"}:
        semantic = value["policy"]["faithfulness"]
        semantic["policy_digest"] = gate._digest({k: v for k, v in semantic.items() if k != "policy_digest"})
        value["quality_evaluation"]["policy"] = deepcopy(semantic)
    value["binding"]["policy_digest"] = gate._digest(value["policy"])
    assert (await check(monkeypatch, value, ref))["status"] != "passed"
