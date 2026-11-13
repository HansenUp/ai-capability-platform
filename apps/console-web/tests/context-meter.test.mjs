import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {contextMeterView,contextBudgetView}=await import(moduleUrl(new URL('../src/context-meter.ts',import.meta.url)));
const part={status:'estimated',tokens:7,source:'actual-logical-payload-estimator'};
const view={schema:'actual-request-context-v1',scope:'synthetic-mock-adapter-input',complete:true,total:{...part,tokens:50},partitions:Object.fromEntries(['system','skills','tools','retrieval','history','memory','framing'].map(k=>[k,{...part}])),unknown_reasons:[]};
test('上下文展示接受逐分区有来源估算，不从工具数量推导',()=>{assert.deepEqual(contextMeterView(view),view);});
test('媒体未知保留null，不补零或伪精确值',()=>{const v=structuredClone(view);v.complete=false;v.total={status:'unknown',tokens:null,source:'media-unknown'};v.partitions.history={...v.total};v.unknown_reasons=['media_tokenization_unknown'];assert.deepEqual(contextMeterView(v),v);});
for(const [name,change] of [['旧配置字节数',v=>v.schema='bytes'],['缺分区',v=>delete v.partitions.tools],['伪完整数字',v=>v.complete=false],['未知补零',v=>{v.total.status='unknown';v.total.tokens=0;}],['无来源',v=>delete v.total.source],['负数',v=>v.total.tokens=-1]])test('拒绝'+name,()=>{const v=structuredClone(view);change(v);assert.equal(contextMeterView(v),null);});

test('展示预算须合法且来源独立，缺失不推断为零',()=>{const b={max_input_tokens:100,limits:{history:4},require_complete:true};assert.deepEqual(contextBudgetView(b),b);for(const v of [null,{}, {...b,limits:{wrong:4}},{...b,limits:{history:0}},{...b,max_input_tokens:NaN},{...b,require_complete:'true'}])assert.equal(contextBudgetView(v),null);assert.deepEqual(contextBudgetView({...b,max_input_tokens:null}),{...b,max_input_tokens:null});});
