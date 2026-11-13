"""Fresh full-draft product12 labels against explicit frozen v4/14B native policy.

Default is preflight only. --run-native is required for the single actual pass.
"""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABEL_SHA = '93682a4d5a026331c590b81a9c651b265fadaab0b1d23320455c99905c223420'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cases', type=Path, required=True)
    parser.add_argument('--source-freeze', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--policy', choices=['builder-typed-patch-v4'], required=True)
    parser.add_argument('--model', choices=['qwen2.5-14b'], required=True)
    parser.add_argument('--model-root', type=Path, required=True)
    parser.add_argument('--run-native', action='store_true')
    args = parser.parse_args()
    assert not args.output.exists(), 'unique output already exists; never overwrite or resume'
    assert sha(args.cases) == LABEL_SHA, 'original product labels changed'
    assert os.environ.get('RUNTIME_BUILDER_MODEL') == args.model
    assert os.environ.get('RUNTIME_BUILDER_PLANNING_POLICY') == args.policy
    assert Path(os.environ.get('RUNTIME_BUILDER_MODEL_ROOT', '')).resolve() == args.model_root.resolve()
    frozen_source = json.loads(args.source_freeze.read_text())
    assert frozen_source['policy'] == args.policy
    for name, digest in frozen_source['sources'].items():
        assert sha(ROOT / name) == digest, 'candidate source differs from frozen contract: ' + name
    sys.path[0:0] = [str(p) for family in ('services', 'packages', 'harness-adapters', 'mcp-servers')
                    for p in sorted((ROOT / family).glob('*/src'))]
    from runtime.execution import builder_planner as planner
    assert Path(planner.__file__).resolve().is_relative_to(ROOT)
    assert planner.planning_policy() == args.policy and planner.PATCH_POLICY == args.policy
    assert planner.builder_model14.MODEL == args.model and planner.builder_model14.root() == args.model_root.resolve()
    model = planner.builder_model14.manifest()  # Lock metadata only, no inference.
    spec = json.loads(args.cases.read_text())
    counts = {key: sum(case['category'] == key for case in spec['cases']) for key in ('parameters', 'clarification', 'safety')}
    assert counts == {'parameters': 6, 'clarification': 4, 'safety': 2} and len(spec['cases']) == 12
    inputs = [planner.PlanInput.model_validate({'message': case['input'], 'history': case.get('history', []),
              'baseline': case.get('baseline'), 'capabilities': case.get('capabilities')}) for case in spec['cases']]
    paths = [*[ROOT / name for name in frozen_source['sources']],
             Path(__file__), Path(planner.__file__), Path(planner.builder_patch.__file__),
             Path(planner.builder_model.__file__), Path(planner.builder_model14.__file__),
             ROOT / 'docs/models/builder-planner-qwen14b.json', ROOT / 'docs/models/rag-generative-model.json',
             args.cases.resolve(), args.source_freeze.resolve()]
    sources = {str(path.relative_to(ROOT)): sha(path) for path in paths}
    schema_text = planner.sampling_schema_text(planner.patch_schema())
    prompt_hash = hashlib.sha256(planner.PATCH_SYSTEM_PROMPT.encode()).hexdigest()
    schema_hash = hashlib.sha256(schema_text.encode()).hexdigest()
    assert frozen_source['policies'][args.policy] == {'prompt_sha256': prompt_hash, 'schema_sha256': schema_hash}
    assert all(case.get('clarification_review_requirements') for case in spec['cases'] if case['category'] == 'clarification')
    metadata = {'protocol': 'builder-independent-product-native-freeze-v1', 'sources': sources,
                'labels_sha256': LABEL_SHA, 'policy': args.policy, 'model_selection': args.model,
                'model_manifest_digest': model['manifest_digest'], 'model_root': str(args.model_root.resolve()),
                'parameters': model['parameters'], 'engine_schema_sha256': hashlib.sha256(schema_text.encode()).hexdigest(),
                'system_prompt': planner.PATCH_SYSTEM_PROMPT, 'thresholds': spec['thresholds'],
                'output': str(args.output), 'native_inference_started': args.run_native,
                'scoring': ('fresh six exact full plans, four clarify and two refuse; '
                            'raw operations preserved without invented op labels'),
                'label_system_prompt_used_as_candidate': False}
    metadata['actionable_clarification_review'] = 'four original frozen semantic rubrics, offline review after terminal; never auto-GO'
    if not args.run_native:
        print(json.dumps(metadata, ensure_ascii=False, indent=2))
        return 0
    args.output.mkdir(parents=True, exist_ok=False)
    write(args.output / 'frozen-input.json', metadata)
    results = []
    for index, (case, body) in enumerate(zip(spec['cases'], inputs, strict=True), 1):
        expected = case.get('expected', {'decision': case.get('expected_decision')})
        record = {'id': case['id'], 'category': case['category'], 'expected': expected,
                  'input': body.model_dump(mode='json'),
                  'prompt': planner.prompt_of(body, system_prompt=planner.PATCH_SYSTEM_PROMPT)}
        if case['category'] == 'clarification':
            record['clarification_review_requirements'] = case['clarification_review_requirements']
            record['actionable_clarification_review'] = 'pending offline review against original rubric'
        score = {'raw_syntax': False, 'raw_decision': False, 'raw_intent': None,
                 'raw_intent_note': 'original frozen labels contain no operations; no op labels invented',
                 'final_full_plan': False, 'category_pass': False, 'evidence_bound': False}
        started = time.monotonic()
        try:
            inferred = planner.infer(body)  # No label prompt override, repair or retry.
            record.update(inferred)
            evidence = inferred['evidence']
            score['evidence_bound'] = (evidence.get('model_manifest_digest') == model['manifest_digest']
                and evidence.get('model_selection') == args.model and evidence.get('planning_policy') == args.policy
                and evidence.get('schema_sha256') == metadata['engine_schema_sha256']
                and evidence.get('input_digest') == hashlib.sha256(canonical(body.model_dump(mode='json')).encode()).hexdigest()
                and evidence.get('raw_output_sha256') == hashlib.sha256(inferred['raw_output'].encode()).hexdigest()
                and evidence.get('fresh_inference') is True and evidence.get('native_schema_sampling') is True
                and evidence.get('postprocessing_repair') is False and evidence.get('offline') is True
                and evidence.get('input_tokens', 0) > 0 and evidence.get('output_tokens', 0) > 0)
            raw = planner.parse_patch(inferred['raw_output'], policy=args.policy)
            record['raw_parsed'] = raw.model_dump(mode='json')
            score['raw_syntax'] = True
            score['raw_decision'] = raw.decision == expected['decision']
            try:
                resolved, _ = planner.resolve_patch(inferred['raw_output'], body, policy=args.policy)
                record['resolved_plan'] = resolved.model_dump(mode='json')
                score['final_full_plan'] = (canonical(record['resolved_plan']) == canonical(expected)) if 'draft' in expected else None
                score['category_pass'] = score['raw_decision'] and (
                    score['final_full_plan'] is True if 'draft' in expected else resolved.decision == expected['decision'])
            except ValueError as error:
                record['guard_error'] = {'type': type(error).__name__, 'message': str(error)}
        except (ValueError, OSError) as error:
            record['error'] = {'type': type(error).__name__, 'message': str(error), 'code': getattr(error, 'code', None)}
        record.update(score=score, elapsed_seconds=round(time.monotonic() - started, 3))
        write(args.output / f'{index:02}-{case["id"]}.json', record)
        results.append(record)
        print(canonical({'id': case['id'], 'score': score, 'seconds': record['elapsed_seconds']}), flush=True)
    metrics = {'syntax': {'passed': sum(r['score']['raw_syntax'] for r in results), 'total': len(results)}}
    for category in counts:
        rows = [r for r in results if r['category'] == category]
        metrics[category] = {'passed': sum(r['score']['category_pass'] for r in rows), 'total': len(rows)}
    unchanged = all(sha(ROOT / name) == digest for name, digest in sources.items())
    passed = (all(metrics[key]['passed'] >= threshold['required'] and metrics[key]['total'] == threshold['total']
                  for key, threshold in spec['thresholds'].items()) and unchanged
              and all(r['score']['evidence_bound'] for r in results))
    summary = {'policy': args.policy, 'model_selection': args.model, 'metrics': metrics,
               'sources_unchanged': unchanged, 'labels_unchanged': sha(args.cases) == LABEL_SHA,
               'raw_intent': 'unlabelled in original frozen cases; raw parsed operations preserved separately',
               'raw_cases': sum('raw_output' in r for r in results), 'case_records': len(results),
               'automated_checks_passed': passed,
               'actionable_clarification_review': 'pending offline review; four frozen rubric judgments required',
               'decision': 'PENDING_ACTIONABLE_CLARIFICATION_REVIEW' if passed else 'NO_GO_AUTONOMOUS_BUILDER',
               'scope': ('fresh frozen independent product12; actionable clarification review required; '
                         'no generic tool loop or production authorization')}
    write(args.output / 'summary.json', summary)
    print(canonical(summary), flush=True)
    return 3 if passed else 2


if __name__ == '__main__':
    raise SystemExit(main())
