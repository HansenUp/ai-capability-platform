"""Dependent validation job for the one in-progress approved download; no download/retry itself."""
from pathlib import Path
import datetime,json,os,subprocess,sys,time
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs/evidence/h8-mainline-20261107/model'
STATE=OUT/'candidate-validation-state.json'
DEADLINE=datetime.datetime.fromisoformat('2026-11-07T21:09:12+00:00')
def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
def state(phase,**fields):write(STATE,{'phase':phase,'pid':os.getpid(),'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),**fields})
def main():
 state('WAITING_FOR_VERIFIED_CANDIDATE',source_log='qwen7b-download-resumed.log')
 while datetime.datetime.now(datetime.timezone.utc)<DEADLINE:
  log=OUT/'qwen7b-download-resumed.log'
  if log.exists() and 'CANDIDATE_READY' in log.read_text(errors='replace')[-2000:]:break
  time.sleep(5)
 else:state('STOPPED_BEFORE_LATE_LONG_TASK');return 2
 for family in ('services','packages','harness-adapters','mcp-servers'):sys.path.extend(str(p) for p in sorted((ROOT/family).glob('*/src')))
 os.environ['RUNTIME_BUILDER_MODEL']='qwen2.5-7b'
 from runtime.execution import builder_model as model,builder_planner as planner
 state('VERIFYING_ARTIFACTS')
 spec=model.verify();state('ACTUAL_CPU_SMOKE',model_manifest_digest=spec['manifest_digest'])
 body=planner.PlanInput(message='新建公开问候草稿。人设逐字为：你好。模型default-chat，harness为null，config为tools空数组。只提案。')
 record={'input':body.model_dump(mode='json'),'purpose':'actual CLI compatibility/token/latency smoke, not model quality qualification'}
 try:
  record.update(planner.infer(body));record['parsed']=planner.parse_plan(record['raw_output']).model_dump(mode='json');record['status']='COMPLETE_OUTPUT'
 except (ValueError,OSError) as exc:
  record['error']={'type':type(exc).__name__,'code':getattr(exc,'code',None),'message':str(exc)};record['status']='FAILED'
 write(OUT/'qwen7b-cpu-smoke.json',record)
 if record['status']!='COMPLETE_OUTPUT':state('SMOKE_FAILED',evidence='qwen7b-cpu-smoke.json');return 2
 results={}
 for name,cases in [('qwen7b-b0-first',ROOT/'evals/builder_b0_cases.json'),('qwen7b-holdout-first',ROOT/'evals/builder_planner_holdout_20261107.json')]:
  if datetime.datetime.now(datetime.timezone.utc)>=DEADLINE:state('STOPPED_BEFORE_LATE_LONG_TASK',results=results);return 2
  state('RUNNING_FIXED_BENCHMARK',case_set=name)
  with (OUT/(name+'.log')).open('w') as log:
   done=subprocess.run([str(ROOT/'.venv/bin/python'),str(ROOT/'evals/benchmark_builder_native_schema.py'),'--cases',str(cases),'--output',str(OUT/name)],cwd=ROOT,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT,timeout=2400)
  results[name]={'exit_code':done.returncode,'summary':json.loads((OUT/name/'summary.json').read_text()) if (OUT/name/'summary.json').exists() else None}
 state('VALIDATION_FINISHED',results=results)
 return 0 if all(v['exit_code']==0 for v in results.values()) else 2
if __name__=='__main__':raise SystemExit(main())
