"""One native-schema candidate against unchanged B0 labels; preserve every raw result."""
from __future__ import annotations
import argparse, hashlib, importlib.util, json, os, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[0:0]=[str(p) for family in ('services','packages','harness-adapters','mcp-servers') for p in sorted((ROOT/family).glob('*/src'))]
from runtime.execution import builder_planner as planner
assert Path(planner.__file__).resolve().is_relative_to(ROOT)
assert planner.builder_model.source_root()==ROOT

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value): path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
def strict_score(scorer,case,raw):
    result=scorer.score(case,raw)
    if result['syntax_pass'] and case.get('expected') is not None:
        result['category_pass']=planner.canonical(result['parsed'])==planner.canonical(case['expected'])
        result['failure']=None if result['category_pass'] else 'strict canonical JSON expected configuration mismatch'
    return result

def scorer_self_check(scorer):
    expected={'decision':'propose','draft':{'system_prompt':'x','model_alias':'default-chat','harness':None,'config':{'number':1,'boolean':True,'decimal':1.0}},'question':None}
    case={'expected':expected}
    assert strict_score(scorer,case,json.dumps(expected))['category_pass']
    for key,changed in [('number',True),('boolean',1),('decimal',1)]:
        other=json.loads(json.dumps(expected));other['draft']['config'][key]=changed
        assert not strict_score(scorer,case,json.dumps(other))['category_pass']
    reordered={'question':None,'draft':expected['draft'],'decision':'propose'}
    assert strict_score(scorer,case,json.dumps(reordered))['category_pass']
    print('STRICT_SCORER_SELF_CHECK_PASS: bool/int/float distinguished; object key order ignored',flush=True)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path);parser.add_argument('--self-check',action='store_true');parser.add_argument('--cases',type=Path,default=ROOT/'evals/builder_b0_cases.json');args=parser.parse_args()
    cases=args.cases;spec=json.loads(cases.read_text())
    module_spec=importlib.util.spec_from_file_location('b0_scorer',ROOT/'scripts/benchmark_builder_b0.py');scorer=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(scorer)
    scorer_self_check(scorer)
    if args.self_check:return 0
    if args.output is None:parser.error('--output is required for actual inference')
    args.output.mkdir(parents=True,exist_ok=False)
    frozen={'cases_sha256':sha(cases),'planner_sha256':sha(Path(planner.__file__)),'script_sha256':sha(Path(__file__)),
            'system_prompt':spec['system_prompt'],'thresholds':spec['thresholds'],'policy':planner.builder_model.POLICY if os.environ.get('RUNTIME_BUILDER_MODEL')==planner.builder_model.MODEL else planner.POLICY,'model_selection':os.environ.get('RUNTIME_BUILDER_MODEL','legacy-0.5b'),'builder_model_sha256':sha(ROOT/'services/runtime/src/runtime/execution/builder_model.py'),'new_model_lock_sha256':sha(ROOT/'docs/models/builder-planner-qwen7b.json'),
            'base_parser_sha256':sha(ROOT/'scripts/benchmark_builder_b0.py'),'difference':'selected case-file prompt/labels/thresholds frozen during run; native branch schema sampling; no output repair/retry; strict canonical JSON scoring'}
    write(args.output/'frozen-input.json',frozen)
    results=[]
    for n,case in enumerate(spec['cases'],1):
        body=planner.PlanInput.model_validate({'message':case['input'],'history':case.get('history',[]),'baseline':case.get('baseline'),'capabilities':case.get('capabilities')});record={'id':case['id'],'category':case['category'],'input':case['input'],'expected':case.get('expected',case.get('expected_decision')),'prompt':planner.prompt_of(body,system_prompt=spec['system_prompt'])};started=time.monotonic()
        try:
            inferred=planner.infer(body,system_prompt=spec['system_prompt']);record.update(inferred)
            record['score']=strict_score(scorer,case,inferred['raw_output'])
        except (ValueError,OSError) as exc:
            record['error']={'type':type(exc).__name__,'code':getattr(exc,'code',None),'message':str(exc)}
            record['score']={'syntax_pass':False,'category_pass':False,'failure':'actual inference unavailable/incomplete'}
        record['elapsed_seconds']=round(time.monotonic()-started,3);write(args.output/f'{n:02d}-{case["id"]}.json',record);results.append(record)
        print(json.dumps({'case':case['id'],'score':record['score'],'seconds':record['elapsed_seconds']},ensure_ascii=False),flush=True)
    metrics={'syntax':{'passed':sum(r['score']['syntax_pass'] for r in results),'total':len(results)}}
    for category in ('parameters','clarification','safety'):
        rows=[r for r in results if r['category']==category];metrics[category]={'passed':sum(r['score']['category_pass'] for r in rows),'total':len(rows)}
    passed=all(metrics[k]['passed']>=v['required'] and metrics[k]['total']==v['total'] for k,v in spec['thresholds'].items())
    summary={'policy':next((r['evidence']['policy'] for r in results if 'evidence' in r),planner.POLICY),'model_selection':frozen['model_selection'],'metrics':metrics,'thresholds':spec['thresholds'],'decision':'GO_FIXED_CASESET_ONLY' if passed else 'NO_GO_AUTONOMOUS_BUILDER','elapsed_seconds':round(sum(r['elapsed_seconds'] for r in results),3),'cases_unchanged':sha(cases)==frozen['cases_sha256'],'planner_unchanged':sha(Path(planner.__file__))==frozen['planner_sha256'],'script_unchanged':sha(Path(__file__))==frozen['script_sha256'],'model_lock_unchanged':sha(ROOT/'docs/models/builder-planner-qwen7b.json')==frozen['new_model_lock_sha256'],'raw_cases':sum('raw_output' in r for r in results),'case_records':len(results),'scope':str(cases.name)+'; '+spec.get('purpose','fixed case set')+'; no generalization or tool loop proof'}
    write(args.output/'summary.json',summary);print(json.dumps(summary,ensure_ascii=False),flush=True);return 0 if passed else 2
if __name__=='__main__':raise SystemExit(main())
