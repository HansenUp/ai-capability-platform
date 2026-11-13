"""Offline observation of a terminal native run; never changes its score/labels."""
import argparse
import hashlib
import json
from pathlib import Path


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    assert (args.directory / 'summary.json').is_file(), 'review only after the original run reaches terminal summary'
    output = args.directory / 'offline-raw-json-observation.json'
    assert not output.exists(), 'preserve first offline observation'
    rows = []
    for path in sorted(args.directory.glob('[0-9][0-9]-*.json')):
        record = json.loads(path.read_text())
        raw, duplicates = record.get('raw_output'), []
        row = {'id': record['id'], 'literal_json': False, 'finite_values': False, 'duplicate_keys': duplicates,
               'strict_patchplan_pass_original': record['score']['raw_syntax'],
               'resolved_plan_original': record.get('resolved_plan'), 'guard_error_original': record.get('guard_error'),
               'category_pass_original': record['score']['category_pass']}
        def pairs(items):
            value = {}
            for key, item in items:
                if key in value:
                    duplicates.append(key)
                value[key] = item
            return value
        def reject_constant(value):
            raise ValueError('non-JSON constant: ' + value)
        if isinstance(raw, str):
            row['raw_sha256'] = hashlib.sha256(raw.encode()).hexdigest()
            try:
                parsed = json.loads(raw, object_pairs_hook=pairs, parse_constant=reject_constant)
                row['literal_json'] = True
                try:
                    canonical(parsed)
                    row['finite_values'] = True
                except ValueError:
                    pass
                row['literal_decision'] = parsed.get('decision') if isinstance(parsed, dict) else None
                if not rows and isinstance(parsed, dict):
                    profiles = record['input'].get('capabilities', {}).get('models', {}).get('items', [])
                    operations = parsed.get('operations', [])
                    observed = {profile['profile_id']: profile for profile in profiles}
                    comparisons = []
                    for selection in operations:
                        if selection.get('op') != 'apply_model_profile' or selection.get('profile_id') not in observed:
                            continue
                        profile = observed[selection['profile_id']]
                        bindings = [(('model_alias',), profile['model_alias']), (('harness',), profile['harness'])]
                        bindings += [(('config', key), value) for key, value in profile['config'].items()]
                        for operation in operations:
                            path_parts = tuple(operation.get('path', []))
                            for fixed_path, fixed_value in bindings:
                                if path_parts == fixed_path:
                                    same = operation.get('op') in {'set', 'replace'} and canonical(operation.get('value')) == canonical(fixed_value)
                                    comparisons.append({'operation': operation, 'profile_path': list(fixed_path),
                                        'profile_value': fixed_value, 'same_exact_value': same,
                                        'observation': 'same-value redundant overlapping write' if same else 'conflicting overlapping write'})
                    row['first_profile_overlap_observations'] = comparisons
            except (ValueError, TypeError) as error:
                row['literal_json_error'] = str(error)
        rows.append(row)
    result = {'scope': 'offline literal JSON versus strict typed patch and original final draft; no rerun or regrading',
              'literal_json_passed': sum(row['literal_json'] for row in rows),
              'strict_patchplan_passed_original': sum(row['strict_patchplan_pass_original'] for row in rows),
              'total': len(rows), 'original_driver_and_scores_modified': False, 'rows': rows}
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    print(json.dumps({key: value for key, value in result.items() if key != 'rows'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
