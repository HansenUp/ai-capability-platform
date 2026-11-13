import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {mutationObserved}=await import(moduleUrl(new URL('../src/lifecycle-receipt.ts',import.meta.url)));
const row={agent_id:'a',version:'1',status:'draft',system_prompt:'p',model_alias:'m',harness:'mock',config:{b:2,a:1},eval_run_ref:null,canary:{percent:100,allowlist:[]}};
test('read-back never clears unknown save for absent, wrong, published or changed contents',()=>{
 const intent={method:'POST',path:'/agents',description:'save',body:{...row,config:{a:1,b:2}}};
 assert.equal(mutationObserved(intent,[row]),true);
 for(const rows of [[],[{...row,version:'2'}],[{...row,status:'published'}],[{...row,system_prompt:'different'}]])assert.equal(mutationObserved(intent,rows),false);
});
test('promotion read-back binds exact version, rollout, allowlist and reference',()=>{
 const intent={method:'POST',path:'/agents/a/versions/1/publish',description:'publish',body:{canary_percent:10,canary_allowlist:['human:alice'],eval_run_ref:'quality:one'}};
 const published={...row,status:'published',eval_run_ref:'quality:one',canary:{percent:10,allowlist:['human:alice']}};
 assert.equal(mutationObserved(intent,[published]),true);
 for(const changed of [{eval_run_ref:'quality:other'},{canary:{percent:100,allowlist:[]}},{version:'2'}])assert.equal(mutationObserved(intent,[{...published,...changed}]),false);
 assert.equal(mutationObserved({...intent,path:'/unknown'},[published]),false);
});
test('visibility read-back requires actual matching server response',()=>{
 const intent={method:'PUT',path:'/agents/a/visibility',description:'visibility',body:{groups:['g'],roles:[],allowlist:[]}};
 assert.equal(mutationObserved(intent,[row]),false);
 assert.equal(mutationObserved(intent,[row],intent.body),true);
 assert.equal(mutationObserved(intent,[row],{...intent.body,groups:[]}),false);
});
