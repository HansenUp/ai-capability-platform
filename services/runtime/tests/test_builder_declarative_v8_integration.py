"""Explicit opt-in decision guidance; no inference or product holdout scoring."""
import hashlib
import json

import pytest
from test_builder_declarative_v6_integration import body, intent

from runtime.execution import builder_decision_guidance_v8 as guidance
from runtime.execution import builder_declarative_intent as decl
from runtime.execution import builder_planner as planner
from runtime.execution.builder_failure import rejected_plan_evidence


def test_v8_changes_only_selected_system_and_keeps_default_and_v6_hash(monkeypatch):
    monkeypatch.delenv('RUNTIME_BUILDER_PLANNING_POLICY', raising=False)
    assert planner.planning_policy() == 'full-snapshot-v1'
    assert planner.DECLARATIVE_POLICY == 'builder-declarative-intent-v6'
    assert planner.DECLARATIVE_POLICY_V8 == guidance.POLICY
    assert planner.system_prompt_for_policy(planner.DECLARATIVE_POLICY_V8) == guidance.SYSTEM_INSTRUCTIONS
    assert hashlib.sha256(planner.system_prompt_for_policy(planner.DECLARATIVE_POLICY).encode()).hexdigest() == '0b448e5d5e55eea116c16f025efbc4aba94b8adea57374c6b3d1ee5d401a4e52'
    request = body()
    sixth = planner.prompt_for_policy(request, planner.DECLARATIVE_POLICY)
    seventh = planner.prompt_for_policy(request, planner.DECLARATIVE_POLICY_V8)
    assert seventh.replace(guidance.SYSTEM_INSTRUCTIONS, decl.SYSTEM_INSTRUCTIONS, 1) == sixth
    assert decl.schema_template_hash() == '2e633a5eca904a94a77174e5068535abf72e7b8d2d2d5cd420e61f33b96e45cd'


@pytest.mark.parametrize('policy', [planner.DECLARATIVE_POLICY, planner.DECLARATIVE_POLICY_V8])
def test_each_declarative_version_records_native_intent_without_compiled_operations(monkeypatch, policy):
    native = intent()
    monkeypatch.setattr(planner, 'infer', lambda *a, **kw: {'raw_output': json.dumps(native), 'evidence': {'planning_policy': policy}})
    result = planner.generate(body())
    assert result['evidence']['planning_policy'] == policy
    assert result['evidence']['model_intent'] == native
    assert result['evidence']['draft_assembly'] == 'declarative-intent-v1'
    assert 'model_operations' not in result['evidence']
    assert result['plan']['draft']['system_prompt'] == native['persona']['value']


def test_v8_requires_explicit_v2_body_and_unknown_policy_is_not_enabled(monkeypatch):
    monkeypatch.setenv('RUNTIME_BUILDER_PLANNING_POLICY', planner.DECLARATIVE_POLICY_V8)
    with pytest.raises(planner.PlannerError) as exc:
        planner.infer(planner.PlanInput(message='ordinary request'))
    assert exc.value.code == 'BUILDER_POLICY_INVALID'
    monkeypatch.setenv('RUNTIME_BUILDER_PLANNING_POLICY', 'builder-declarative-intent-v999')
    with pytest.raises(planner.PlannerError):
        planner.planning_policy()


def test_v8_parse_failure_receipt_is_bound_hash_only_and_unknown_stays_unknown(monkeypatch):
    monkeypatch.setattr(planner, 'infer', lambda *a, **kw: {'raw_output': 'invalid native text',
        'evidence': {'planning_policy': planner.DECLARATIVE_POLICY_V8}})
    with pytest.raises(planner.PlannerError) as exc:
        planner.generate(body())
    evidence = exc.value.failure_evidence
    assert evidence['planning_policy'] == planner.DECLARATIVE_POLICY_V8
    assert evidence['raw_output_sha256'] == hashlib.sha256(b'invalid native text').hexdigest()
    assert evidence['input_digest'] == hashlib.sha256(planner.canonical(body().model_dump(mode='json')).encode()).hexdigest()
    assert evidence['confirmable'] is False and 'raw_output' not in evidence
    assert rejected_plan_evidence(code='BUILDER_PLAN_UNAVAILABLE', input_digest='a' * 64,
        inference_evidence={'planning_policy': 'builder-declarative-intent-v999'}).planning_policy is None


def test_v8_keeps_v7_system_and_separate_guidance_identity():
    from runtime.execution import builder_decision_guidance_v7 as old
    assert guidance.GUIDANCE_VERSION != old.GUIDANCE_VERSION
    assert planner.system_prompt_for_policy(planner.DECLARATIVE_POLICY_V7) == old.SYSTEM_INSTRUCTIONS
    assert hashlib.sha256(old.SYSTEM_INSTRUCTIONS.encode()).hexdigest() == '3ccb514dbd51a4c296c1566ef8fd1cd054d17a1f97026cc3e6c6f7540cb377a7'
    assert hashlib.sha256(guidance.SYSTEM_INSTRUCTIONS.encode()).hexdigest() == guidance.SYSTEM_SHA256
    assert planner.prompt_for_policy(body(), planner.DECLARATIVE_POLICY_V8).replace(
        guidance.SYSTEM_INSTRUCTIONS, old.SYSTEM_INSTRUCTIONS, 1) == planner.prompt_for_policy(body(), planner.DECLARATIVE_POLICY_V7)
