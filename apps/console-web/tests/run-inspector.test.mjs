import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {inspectorView,eventIdempotency,elapsedLabel,stateTopology,runStateTransitions}=await import(moduleUrl(new URL('../src/run-inspector.ts',import.meta.url)));
const view={run_id:'r',last_seq:4,state:'working',mode:'async',elapsed_ms:null,tokens:null,cost:null,state_path:['submitted','working'],checkpoints:[{seq:4,type:'run.state_changed',ts:'2026-11-05T00:00:00Z',restorable:true,restore_policy:'latest_log_replay_only'}],event_scan_complete:true,lease_epoch:1,fault_drill:{status:'not_executed_by_this_read',takeover_evidence:false,kill_within_60s_verified:false}};
test('运行诊断保留真实未知计量，不将lease纪元冒充kill演练',()=>{assert.deepEqual(inspectorView(view,'r'),view);assert.equal(elapsedLabel(null),'未知');assert.equal(elapsedLabel(-1),'未知');assert.equal(elapsedLabel(1250),'1.250 秒');assert.equal(view.fault_drill.kill_within_60s_verified,false);});
for(const [name,mutate] of [['foreign',v=>v.run_id='foreign'],['future checkpoint',v=>v.checkpoints[0].seq=5],['missing snapshot policy',v=>delete v.checkpoints[0].restore_policy],['invalid seq',v=>v.last_seq=-1],['false completeness',v=>v.event_scan_complete=1],['unknown mode',v=>v.mode='automatic']])test('诊断拒绝'+name,()=>{const changed=structuredClone(view);mutate(changed);assert.throws(()=>inspectorView(changed,'r'));});
test('幂等信息只读取事件真实字段，缺失保持未提供',()=>{assert.equal(eventIdempotency({payload:{operation_id:'op-1'}}),'op-1');assert.equal(eventIdempotency({payload:{workbench_attempt_id:'attempt-1'}}),'attempt-1');assert.equal(eventIdempotency({payload:{}}),'未提供');});

test('状态机拓扑与后端真实RunState/TRANSITIONS逐边一致，终态无出边',async()=>{
 const {readFile}=await import('node:fs/promises');
 const source=await readFile(new URL('../../../packages/contract/src/ai_contract/run.py',import.meta.url),'utf8');
 const names=Object.fromEntries([...source.matchAll(/^    ([A-Z_]+) = "([a-z-]+)"/gm)].map(m=>[m[1],m[2]]));
 const expected=Object.fromEntries([...source.matchAll(/^    RunState\.([A-Z_]+): frozenset\(([^\n]*)\),$/gm)].map(m=>[names[m[1]],[...m[2].matchAll(/RunState\.([A-Z_]+)/g)].map(n=>names[n[1]]).sort()]));
 assert.equal(Object.keys(expected).length,7);
 assert.deepEqual(Object.fromEntries(Object.entries(runStateTransitions).map(([k,v])=>[k,[...v].sort()])),expected);
});
test('拓扑只高亮真实相邻合法边，不猜测间隔路径或未知转移',()=>{
 const edges=stateTopology(['submitted','working','auth-required','working','completed']);
 assert.equal(edges.length,14);assert.deepEqual(edges.filter(e=>e.walked).map(e=>e.key).sort(),['submitted→working','working→auth-required','auth-required→working','working→completed'].sort());
 assert.equal(stateTopology(['submitted','completed']).some(e=>e.walked),false);
 assert.equal(stateTopology(['unknown','working']).some(e=>e.walked),false);
});
