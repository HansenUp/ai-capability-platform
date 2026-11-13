"""Governed release requires new bound execution, never a copied approval flag."""
from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

import pytest
from test_r2_quality_gate import check, payload

from console_api import quality_gate
from runtime.quality.interactive_evidence import RULES as INTERACTIVE
from runtime.quality.write_evidence import RULES as WRITE


def report(kind):
    reference = 'quality:' + str(uuid4())
    value = payload(reference)
    value['policy'].update(scope=quality_gate.GOVERNED_SCOPE, require_all_governed_cases_passed=True,
                           governed_replay={'interactive': deepcopy(INTERACTIVE) if kind == 'interactive' else None,
                                            'write': deepcopy(WRITE) if kind == 'write' else None,
                                            'comparison': 'exact-final-text-and-bound-new-execution',
                                            'approval_reuse': 'never-copy-source-approval', 'unknown': 'reject'})
    value['binding']['policy_digest'] = quality_gate._digest(value['policy'])
    value['evaluation_scope'] = quality_gate.GOVERNED_SCOPE
    value['governed_evaluation'] = {'schema': 'local-governed-replay-report-v1', 'source_types': [kind],
                                    'selected_count': 1, 'verified_count': 1, 'passed_count': 1,
                                    'policy_digest': value['binding']['policy_digest']}
    return value, reference


@pytest.mark.parametrize('kind', ['interactive', 'write'])
async def test_supported_governed_management_summary_passes(monkeypatch, kind):
    value, reference = report(kind)
    assert (await check(monkeypatch, value, reference))['status'] == 'passed'


@pytest.mark.parametrize('kind', ['interactive', 'write'])
@pytest.mark.parametrize('change', ['missing', 'copied_approval', 'unknown', 'bool_count', 'no_all', 'weak_rule',
                                   'bool_limit', 'mixed', 'scope', 'hash', 'allow_unknown'])
async def test_incomplete_or_relaxed_governed_report_blocks(monkeypatch, kind, change):
    value, reference = report(kind)
    rules = value['policy']['governed_replay']
    summary = value['governed_evaluation']
    if change == 'missing':
        del value['governed_evaluation']
    elif change == 'copied_approval':
        rules['approval_reuse'] = 'copy-source'
    elif change == 'unknown':
        summary['verified_count'] = 0
    elif change == 'bool_count':
        summary['passed_count'] = True
    elif change == 'no_all':
        value['policy']['require_all_governed_cases_passed'] = False
    elif change == 'weak_rule':
        rules[kind]['comparison'] = 'text-only'
    elif change == 'bool_limit':
        rules[kind]['max_interactions' if kind == 'interactive' else 'max_calls'] = True
    elif change == 'mixed':
        rules['write' if kind == 'interactive' else 'interactive'] = deepcopy(WRITE if kind == 'interactive' else INTERACTIVE)
        summary['source_types'] = ['interactive', 'write']
    elif change == 'scope':
        value['evaluation_scope'] = 'model-free-public-exact-text'
    elif change == 'allow_unknown':
        rules['unknown'] = 'allow'
    value['binding']['policy_digest'] = quality_gate._digest(value['policy'])
    summary['policy_digest'] = '0' * 64 if change == 'hash' else value['binding']['policy_digest']
    assert (await check(monkeypatch, value, reference))['status'] != 'passed'
