import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import ts from 'typescript';
const source=readFileSync(new URL('../src/execution-evidence.ts',import.meta.url),'utf8');
const {executionEvidence}=await import('data:text/javascript;base64,'+Buffer.from(ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ESNext}}).outputText).toString('base64'));
const e=(seq,type,payload)=>({seq,type,payload}),hash='a'.repeat(64);
test('验证必须绑定前一模型请求同Schema，取消与工具轮不标通过',()=>{
 const request=e(1,'model.request',{output_schema:{schema_sha256:hash}});
 for(const state of ['passed','failed','cancelled','tool_turn'])assert.equal(executionEvidence([request,e(2,'model.response',{output_schema:{schema_sha256:hash,status:state}})]).schemas[0].status,state);
 assert.equal(executionEvidence([e(2,'model.response',{output_schema:{schema_sha256:hash,status:'passed'}})]).schemas[0].status,'unknown');
 assert.equal(executionEvidence([request,e(2,'model.request',{}),e(3,'model.response',{output_schema:{schema_sha256:hash,status:'passed'}})]).schemas[0].status,'unknown');
});
test('预算与并发缺失不推算为0，拒绝只归纳安全元数据',()=>{
 assert.equal(executionEvidence([]).configuredConcurrency,null);
 const v=executionEvidence([e(1,'run.created',{execution_limits:{max_concurrent_runs:2}}),e(2,'run.error',{code:'CONTEXT_INPUT_BUDGET_EXCEEDED',partition:'history',limit:3,used:8,message:'PRIVATE'})]);
 assert.equal(v.configuredConcurrency,2);assert.deepEqual(v.budgets,[{seq:2,partition:'history',limit:3,used:8}]);assert.ok(!JSON.stringify(v).includes('PRIVATE'));
});
