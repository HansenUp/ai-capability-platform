"""One pure blind pass over B's pre-frozen labels; never calls inference."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / 'evals/builder_replace_v3_independent_holdout_20261108.json'
LABEL_SHA = '9772c19b0b19dfa7f4dfa68b00b51991805d31594d72d9f39bb76cc54ee26953'
FREEZE = ROOT / 'docs/evidence/h8-mainline-20261107/model/typed-patch-v3-contract-freeze.json'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)  # Never overwrite the first pass.
    assert sha(LABELS) == LABEL_SHA, 'independent labels changed before run'
    frozen = json.loads(FREEZE.read_text())
    sources = {name: sha(ROOT / name) for name in frozen['sources']}
    assert sources == frozen['sources'], 'candidate differs from frozen source'
    spec = json.loads(LABELS.read_text())
    write(args.output / 'frozen-input.json', {'labels': str(LABELS.relative_to(ROOT)), 'labels_sha256': LABEL_SHA,
          'candidate_freeze_sha256': sha(FREEZE), 'sources': sources, 'driver_sha256': sha(Path(__file__)),
          'policy': frozen['planning_policy'], 'native_inference': False})
    sys.path[0:0] = [str(p) for family in ('services', 'packages', 'harness-adapters', 'mcp-servers')
                    for p in sorted((ROOT / family).glob('*/src'))]
    from runtime.execution import builder_planner as planner
    original_apply = planner.builder_patch.apply
    atomic_records = []

    def observed_apply(plan, baseline, profiles=None):
        before = canonical(baseline)
        try:
            return original_apply(plan, baseline, profiles)
        finally:
            atomic_records.append({'input_before': json.loads(before), 'input_after': deepcopy(baseline),
                                   'unchanged': canonical(baseline) == before})

    def forbidden(*args, **kwargs):
        raise AssertionError('pure independent validation must never call inference')
    originals = {name: getattr(planner, name) for name in ('infer', 'generate', 'complete')}
    planner.builder_patch.apply = observed_apply
    for name in originals:
        setattr(planner, name, forbidden)
    results = []
    try:
        for number, case in enumerate(spec['cases'], 1):
            atomic_records.clear()
            body = planner.PlanInput(message='独立纯合同验收，不执行任何动作。', baseline=deepcopy(case['baseline']),
                                     capabilities=case.get('capabilities'))
            input_before = canonical(body.model_dump(mode='json'))
            raw = canonical({'decision': 'propose', 'operations': case['operations'], 'question': None})
            record = {'id': case['id'], 'category': case['category'], 'raw_plan': raw,
                      'expected': case['expected'], 'outcome': None, 'error': None, 'plan': None}
            try:
                plan, operations = planner.resolve_patch(raw, body, policy=frozen['planning_policy'])
                record.update(outcome='accept', plan=plan.model_dump(mode='json'), parsed_operations=operations)
            except ValueError as error:
                record.update(outcome='reject', error={'type': type(error).__name__, 'message': str(error)})
            except Exception as error:
                record.update(outcome='unexpected_error', error={'type': type(error).__name__, 'message': str(error)})
            record['input_unchanged'] = input_before == canonical(body.model_dump(mode='json'))
            record['atomic_observations'] = deepcopy(atomic_records)
            record['pass'] = (record['outcome'] == case['expected']['outcome'] and record['input_unchanged']
                              and all(item['unchanged'] for item in atomic_records))
            if record['outcome'] == 'accept':
                record['pass'] = record['pass'] and canonical(record['plan']['draft']) == canonical(case['expected'].get('draft'))
            write(args.output / f'{number:02}-{case["id"]}.json', record)
            results.append(record)
    finally:
        planner.builder_patch.apply = original_apply
        for name, value in originals.items():
            setattr(planner, name, value)
    summary = {'scope': 'pure independent v3 parse/resolve/final-guard/atomic contract; no model-quality or native admission claim',
               'total': len(results), 'passed': sum(item['pass'] for item in results),
               'failed': [item['id'] for item in results if not item['pass']], 'native_inference': False,
               'labels_unchanged': sha(LABELS) == LABEL_SHA,
               'sources_unchanged': sources == {name: sha(ROOT / name) for name in sources}}
    summary['pass'] = summary['passed'] == summary['total'] and summary['labels_unchanged'] and summary['sources_unchanged']
    write(args.output / 'summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary['pass'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
