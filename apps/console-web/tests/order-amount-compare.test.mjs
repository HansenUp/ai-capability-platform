import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {previewOrderAmountCompare,proposeOrderAmountCompare,amountCompareCapability}=await import(moduleUrl(new URL('../src/order-amount-compare-query.ts',import.meta.url)));
const {orderAmountCompareResults}=await import(moduleUrl(new URL('../src/order-amount-compare-result.ts',import.meta.url)));
const args={baseline_since:'2026-10-01T00:00:00Z',baseline_until:'2026-10-02T00:00:00Z',current_since:'2026-10-02T00:00:00Z',current_until:'2026-10-03T00:00:00Z',status:'completed'};
test('amount candidate preserves explicit scope and currency/completeness/zero-base explanations',()=>{
 const p=previewOrderAmountCompare(args);assert.deepEqual(proposeOrderAmountCompare(amountCompareCapability.example).request,p.request);
 assert.deepEqual(previewOrderAmountCompare({...args,baseline_since:'2026-10-01T08:00:00+08:00'}).request,p.request);
 assert.match(p.explanation.join(' '),/CNY\/USD/);assert.match(p.explanation.join(' '),/无该币种/);assert.match(p.explanation.join(' '),/基准金额为0/);
});
for(const patch of [{status:'all'},{currency:'CNY'},{metric:'revenue'},{current_until:'2026-10-04T00:00:00Z'},{current_since:args.baseline_since,current_until:args.baseline_until},{baseline_since:'2026-02-30T00:00:00Z'}])test('reject unsupported amount contract '+JSON.stringify(patch),()=>assert.throws(()=>previewOrderAmountCompare({...args,...patch})));
for(const text of [amountCompareCapability.example+'，发送给老板',amountCompareCapability.example.replace('已完成','全部'),amountCompareCapability.example.replace('订单金额','订单收入'),amountCompareCapability.example.replace('2026-10-01T00:00:00Z','昨天')])test('reject question '+text,()=>assert.throws(()=>proposeOrderAmountCompare(text)));
const row={currency:'CNY',baseline_count:1,current_count:1,baseline_valid:1,current_valid:1,amount_complete:true,reason:null,baseline_minor:'9007199254740993',current_minor:'9007199254740994',delta_minor:'1',relative_numerator:'1',relative_denominator:'9007199254740993'};
const missing={currency:'USD',baseline_count:0,current_count:0,baseline_valid:0,current_valid:0,amount_complete:false,reason:'空币种窗口未知',baseline_minor:null,current_minor:null,delta_minor:null,relative_numerator:null,relative_denominator:null};
const output={profile:'synthetic-order-amount-compare-v1',baseline_since:args.baseline_since,baseline_until:args.baseline_until,current_since:args.current_since,current_until:args.current_until,status_filter:'completed',view_version:'v1',policy_version:'p1',snapshot_guaranteed:false,read_started:'a',read_finished:'b',complete:true,reason:null,groups:[row,missing]};
const events=[{seq:1,type:'tool.requested',payload:{tool:'analytics.order_amount_compare',call_id:'a',input:args}},{seq:2,type:'tool.result',payload:{call_id:'a',status:'ok',output}}];
test('projection retains >2^53 exact amounts, signed deltas and per-currency unknowns',()=>{
 assert.equal(orderAmountCompareResults(events)[0].value.groups[0].delta_minor,'1');
 for(const [baseline,current] of [['0','0'],['0','100'],['100','0'],['100','101'],['100','100']]){
  const e=structuredClone(events),g=e[1].payload.output.groups[0],delta=String(BigInt(current)-BigInt(baseline));
  Object.assign(g,{baseline_minor:baseline,current_minor:current,delta_minor:delta,relative_numerator:baseline==='0'?null:delta,relative_denominator:baseline==='0'?null:baseline});
  assert.equal(orderAmountCompareResults(e)[0].value.groups[0].delta_minor,delta);
 }
});
for(const [label,mutate] of [
 ['mismatched input',e=>e[0].payload.input.status='all'],['wrong tool',e=>e[0].payload.tool='analytics.order_compare'],['failed',e=>e[1].payload.status='error'],['call ID',e=>e[1].payload.call_id='wrong'],['event order',e=>e[1].seq=0],
 ['extra detail',e=>e[1].payload.output.rows=[]],['different window',e=>e[1].payload.output.baseline_since='2026-10-01T00:00:00.001Z'],['missing currency',e=>e[1].payload.output.groups.pop()],['duplicate currency',e=>e[1].payload.output.groups[1]=e[1].payload.output.groups[0]],
 ['floating money',e=>e[1].payload.output.groups[0].baseline_minor=9007199254740992],['wrong delta',e=>e[1].payload.output.groups[0].delta_minor='0'],['wrong denominator',e=>e[1].payload.output.groups[0].relative_denominator='2'],['noncanonical signed zero',e=>e[1].payload.output.groups[0].delta_minor='-0'],['false completeness',e=>e[1].payload.output.groups[0].baseline_valid=0],['boolean count',e=>e[1].payload.output.groups[0].baseline_count=true],['partial money',e=>e[1].payload.output.groups[1].baseline_minor='1'],['unknown passed as zero',e=>e[1].payload.output.groups[1].amount_complete=true],['extra currency field',e=>e[1].payload.output.groups[0].order_id='private'],['over source limit',e=>Object.assign(e[1].payload.output.groups[0],{baseline_count:100,current_count:100,baseline_valid:100,current_valid:100})],
])test('projection refuses '+label,()=>{const e=structuredClone(events);mutate(e);assert.deepEqual(orderAmountCompareResults(e),[]);});
test('whole-source unknown suppresses all currency rows and canonical millisecond echoes match',()=>{
 const e=structuredClone(events);Object.assign(e[1].payload.output,{complete:false,reason:'来源截断',groups:[]});assert.equal(orderAmountCompareResults(e)[0].value.complete,false);
 e[1].payload.output.groups=[row];assert.deepEqual(orderAmountCompareResults(e),[]);
 const m=structuredClone(events);for(const key of ['baseline_since','baseline_until','current_since','current_until']){m[0].payload.input[key]=args[key].replace('00:00:00Z','00:00:00.001Z');m[1].payload.output[key]=m[0].payload.input[key].replace('Z','+00:00');}
 assert.equal(orderAmountCompareResults(m)[0].value.groups[0].delta_minor,'1');
});
