import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {qualityHints,qualityRunSource,qualityCandidateContext,qualityReleaseHref}=await import(moduleUrl(new URL('../src/quality-flow.ts',import.meta.url)));
const hash='a'.repeat(64),ref='quality:11111111-1111-1111-1111-111111111111';
const source={run_id:'run-1',agent_id:'agent',agent_version:'1',last_seq:8,state:'completed'};
const candidate={agent_id:'agent',agent_version:'1',status:'published',config_digest:hash,snapshot_digest:hash,rollout_percent:0};
test('质量URL仅接收有界资源提示，不读取凭据或内容',()=>{
 assert.deepEqual(qualityHints({run:'run-1',agent:'agent',version:'1',last_seq:'008',token:'secret',content:'private'}),{run:'run-1',agent:'agent',version:'1',last_seq:''});
 assert.deepEqual(qualityHints({run:['run-1'],agent:'a\nprivate',version:'x'.repeat(33),last_seq:'9007199254740992'}),{run:'',agent:'',version:'',last_seq:''});
 assert.equal(qualityHints({last_seq:'8'}).last_seq,'8');
});
test('来源仅接受精确已完成Run及安全末序号，不从URL猜快照',()=>{
 assert.deepEqual(qualityRunSource(source,'run-1'),source);
 for(const change of [{run_id:'foreign'},{state:'working'},{last_seq:true},{last_seq:0},{last_seq:Infinity},{agent_id:''},{agent_version:' 1 '}])assert.throws(()=>qualityRunSource({...source,...change},'run-1'));
});
test('候选摘要严格绑定当前Agent版本，未知/坏指纹不当通过',()=>{
 assert.deepEqual(qualityCandidateContext(candidate,'agent','1'),candidate);
 for(const change of [{agent_id:'other'},{agent_version:'2'},{status:'unknown'},{config_digest:'BAD'},{snapshot_digest:null},{rollout_percent:true},{rollout_percent:101}])assert.throws(()=>qualityCandidateContext({...candidate,...change},'agent','1'));
});
test('发布回交只带绑定资源与质量引用，不携带输入或token',()=>{
 const href=qualityReleaseHref('a@b','2',ref),url=new URL(href,'http://127.0.0.1');
 assert.equal(url.pathname,'/manage/releases');assert.deepEqual(Object.fromEntries(url.searchParams),{agent:'a@b',version:'2',quality_ref:ref});
 assert.throws(()=>qualityReleaseHref('agent','1','langfuse:fixture'));assert.throws(()=>qualityReleaseHref('','1',ref));
});
