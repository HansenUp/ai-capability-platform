"""Console must consume authoritative strict aggregates without lowering the new gate."""
from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

import pytest
from test_r2_quality_gate import check, payload

from console_api import quality_gate as gate


def strict_report():
    ref = 'quality:' + str(uuid4())
    value = payload(ref)
    model = {'protocol': 'test-immutable-model', 'revision': 'a' * 40}
    model['manifest_digest'] = gate._digest(model)
    semantic = {
        'schema': 'local-rag-faithfulness-evaluation-v1', 'version': 'cited-claims-nli-v1',
        'model_digest': model['manifest_digest'], 'model_manifest': model,
        'thresholds': {'entailment_min': .8, 'contradiction_max': .1, 'contradiction_min': .5,
                       'semantic_relevance_cosine_min': .35}, 'rules': {'unknown': 'never-passes'},
    }
    semantic['policy_digest'] = gate._digest(semantic)
    value['policy'].update(scope=gate.SEMANTIC_SCOPE, faithfulness=semantic, require_all_semantic_cases_passed=True)
    value['binding']['policy_digest'] = gate._digest(value['policy'])
    value['evaluation_scope'] = gate.SEMANTIC_SCOPE
    value['quality_evaluation'] = {
        'schema': 'rag-faithfulness-report-v1', 'policy': deepcopy(semantic),
        'selected_count': 1, 'evaluated_count': 1, 'passed_count': 1,
        'minimum_scores': {'faithfulness': 1., 'citation_support': 1., 'semantic_equivalence': .99, 'semantic_relevance': .7},
    }
    return ref, value


async def test_strict_summary_passes_without_disclosing_sample_cases(monkeypatch):
    ref, value = strict_report()
    result = await check(monkeypatch, value, ref)
    assert result['status'] == 'passed' and result['sample_details'] is None


@pytest.mark.parametrize('mutation', ['missing', 'unknown', 'incomplete', 'low_support', 'low_semantics', 'nan', 'huge',
                                      'policy_changed', 'threshold_lowered', 'unknown_allowed', 'scope_mismatch'])
async def test_forged_or_unknown_semantics_cannot_use_legacy_pass_flags(monkeypatch, mutation):
    ref, value = strict_report()
    assessment = value['quality_evaluation']
    if mutation == 'missing':
        value.pop('quality_evaluation')
    elif mutation == 'unknown':
        assessment['passed_count'] = 0
    elif mutation == 'incomplete':
        assessment['evaluated_count'] = 0
    elif mutation == 'low_support':
        assessment['minimum_scores']['citation_support'] = .99
    elif mutation == 'low_semantics':
        assessment['minimum_scores']['semantic_equivalence'] = .79
    elif mutation in {'nan', 'huge'}:
        assessment['minimum_scores']['semantic_relevance'] = float('nan') if mutation == 'nan' else 10**1000
    elif mutation == 'policy_changed':
        assessment['policy']['model_digest'] = 'f' * 64
    elif mutation == 'threshold_lowered':
        value['policy']['faithfulness']['thresholds']['entailment_min'] = .1
        value['binding']['policy_digest'] = gate._digest(value['policy'])
    elif mutation == 'unknown_allowed':
        value['policy']['require_all_semantic_cases_passed'] = False
        value['binding']['policy_digest'] = gate._digest(value['policy'])
    elif mutation == 'scope_mismatch':
        value['evaluation_scope'] = 'old-unbound'
    assert (await check(monkeypatch, value, ref))['status'] != 'passed'
