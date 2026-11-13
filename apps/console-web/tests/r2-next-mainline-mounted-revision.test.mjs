import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {saveMountedDraft}=await import(moduleUrl(new URL('../src/resource-mounts.ts',import.meta.url)));
test('挂载保存透传CAS基线并返回下一revision，409保持确定拒绝',async()=>{
 const old=globalThis.fetch;const body={agent_id:'a',version:'1',expected_revision:4,config:{resource_mounts:[]}};let sent;
 try{globalThis.fetch=async(_url,options)=>{sent=JSON.parse(options.body);return Response.json({revision:5});};assert.deepEqual(await saveMountedDraft({user:'u',role:'ADMIN',tenant:'t'},body,'token',new AbortController().signal),{revision:5});assert.deepEqual(sent,body);
 globalThis.fetch=async()=>Response.json({detail:'draft revision conflict'},{status:409});await assert.rejects(saveMountedDraft({user:'u',role:'ADMIN',tenant:'t'},body,'token',new AbortController().signal),e=>e.status===409);
 }finally{globalThis.fetch=old;}
});
