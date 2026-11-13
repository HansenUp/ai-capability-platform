import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {assertQualityReportScope,parseQualityPreview,parseQualityDataset,parseQualityReport,captureIds,isDefiniteQualityRejection}=await import(moduleUrl(new URL('../src/quality-chain.ts',import.meta.url)));
const hash='a'.repeat(64),id='12345678-1234-1234-1234-123456789012';
const preview={run_id:'run_1',preview_digest:hash,source_digest:hash,source_last_seq:7,redaction_policy_version:'public-text-pii-v1',fields:['input','output'],input:'public',expected_output:'echo: public',warnings:['limited']};
const report={report_id:'quality:'+id,regression_id:id,source:'runtime-quality-v1',status:'COMPLETED',selected_count:2,verified_count:2,passed_count:2,pass_rate:1,publish_eligible:true,reasons:[],binding:{},policy:{}};
test('脱敏预览只读服务端字段并要求输入及真实序号',()=>{assert.deepEqual(parseQualityPreview(preview),preview);assert.throws(()=>parseQualityPreview({...preview,fields:['output']}));assert.throws(()=>parseQualityPreview({...preview,source_last_seq:true}));});
test('冻结数据集必须有服务端摘要',()=>{const row={dataset_id:id,agent_id:'agent',owner:'human:a',state:'frozen',revision:2,name:'evaluation',capture_ids:[id],dataset_digest:hash,created_at:'2026-11-06T00:00:00Z'};assert.equal(parseQualityDataset(row).state,'frozen');assert.throws(()=>parseQualityDataset({...row,dataset_digest:null}));});
test('正式报告拒绝fixture来源、错引用和不完整通过',()=>{assert.equal(parseQualityReport(report).publish_eligible,true);for(const change of [{source:'isolated-synthetic'},{report_id:'quality:other'},{verified_count:1},{status:'UNKNOWN'},{pass_rate:null},{passed_count:3},{pass_rate:0.5}])assert.throws(()=>parseQualityReport({...report,...change}));});
test('证据不完整保持未知通过率且不具备资格',()=>{const result=parseQualityReport({...report,status:'UNKNOWN',verified_count:1,passed_count:1,pass_rate:null,publish_eligible:false});assert.equal(result.pass_rate,null);});
test('用例选择不允许重复和错误ID',()=>{assert.deepEqual(captureIds(id),[id]);assert.throws(()=>captureIds(id+'\n'+id));assert.throws(()=>captureIds('unknown'));});
test('超时和服务不可用结果保持未知，不当明确拒绝解锁',()=>{for(const status of [408,500,502,503,504])assert.equal(isDefiniteQualityRejection(status),false);for(const status of [400,401,403,404,409,422])assert.equal(isDefiniteQualityRejection(status),true);});

test('报告必须绑定当前Agent候选配置与选定冻结集，任何范围不符均拒绝',()=>{
 const dataset={dataset_id:id,agent_id:'agent',owner:'human:a',state:'frozen',revision:2,name:'evaluation',capture_ids:[id],dataset_digest:hash,created_at:'2026-11-06T00:00:00Z'};
 const binding={agent_id:'agent',agent_version:'1',config_digest:hash,dataset_id:id,dataset_revision:2,dataset_digest:hash};
 const value=parseQualityReport({...report,binding}),scope={regression_id:id,agent_id:'agent',agent_version:'1',config_digest:hash,dataset};
 assert.doesNotThrow(()=>assertQualityReportScope(value,scope));
 for(const change of [{regression_id:'other'},{agent_id:'other'},{agent_version:'2'},{config_digest:'b'.repeat(64)},{dataset:null},{dataset:{...dataset,dataset_id:'other'}},{dataset:{...dataset,revision:3}},{dataset:{...dataset,dataset_digest:'b'.repeat(64)}}])assert.throws(()=>assertQualityReportScope(value,{...scope,...change}));
 for(const key of ['agent_id','agent_version','config_digest','dataset_id','dataset_revision','dataset_digest'])assert.throws(()=>assertQualityReportScope({...value,binding:{...binding,[key]:'wrong'}},scope));
});

test('v2质量预览保留检索阶段绑定，拒绝伪造正文与非有限分数',()=>{
 const row={chunk_id:id+':0',ordinal:0,rank:1,score:0.75};
 const evidence={schema:'local-synthetic-rag-search-v2',algorithm:'bm25-cosine-rrf-rerank-v1',document_id:id,sha256:hash,query_sha256:hash,answer_sha256:hash,matched:true,pipeline_digest:hash,search:{mode:'hybrid',vector_index_digest:hash,rerank:true},stages:{bm25:[row],vector:[row],fusion:[row],rerank:[row]},citations:[{chunk_sha256:hash,index_digest:hash}]};
 assert.equal(parseQualityPreview({...preview,rag_evidence:evidence}).rag_evidence.search.mode,'hybrid');
 for(const changed of [{pipeline_digest:'wrong'},{stages:{vector:[row]}},{stages:{...evidence.stages,rerank:[{...row,score:Infinity}]}},{citations:[{chunk_sha256:hash,index_digest:hash,text:'raw source'}]},{stages:{...evidence.stages,rerank:[{...row,text:'unexpected body'}]}}])assert.throws(()=>parseQualityPreview({...preview,rag_evidence:{...evidence,...changed}}));
});
