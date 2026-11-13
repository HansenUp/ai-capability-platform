import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {ragReference,ragDocument,ragHint,applyRag,ragEvidence}=await import(moduleUrl(new URL('../src/rag-agent-flow.ts',import.meta.url)));
const ref={document_id:'12345678-1234-1234-1234-123456789abc',version:'1',sha256:'a'.repeat(64),top_k:3};
const doc={...ref,filename:'synthetic.txt',status:'indexed',synthetic:true,chunk_count:1,byte_length:9};
test('query only becomes a fixed reference hint, not a token or authorization',()=>{assert.deepEqual(ragHint({rag_document:ref.document_id,rag_version:'1',rag_sha256:ref.sha256,rag_top_k:'3',token:'secret'}),ref);assert.equal(ragHint({}),null);assert.throws(()=>ragHint({rag_document:ref.document_id}));});
test('malformed or unindexed sources fail closed',()=>{assert.equal(ragDocument(doc).filename,'synthetic.txt');for(const patch of [{version:'2'},{sha256:'bad'},{status:'parsing'},{synthetic:false},{chunk_count:0},{byte_length:65537}])assert.throws(()=>ragDocument({...doc,...patch}));for(const patch of [{top_k:0},{top_k:true},{top_k:4},{document_id:'path/injection'},{extra:1}])assert.throws(()=>ragReference({...ref,...patch}));});
test('explicit indexed binding preserves unrelated configuration and rejects unsupported context',()=>{assert.deepEqual(applyRag({presentation:{name:'name'},tools:['echo']},ref),{presentation:{name:'name'},tools:[],synthetic_rag:ref});for(const config of [{skills:[{name:'s'}]},{hooks:{}},{resource_mounts:[{}]},{user_input:true}])assert.throws(()=>applyRag(config,ref));});
const citation={document_id:ref.document_id,filename:'synthetic.txt',version:'1',index_digest:ref.sha256,chunk_id:ref.document_id+':0',ordinal:0,chunk_sha256:'b'.repeat(64),start:0,end:3,text:'abc'};
const payload={schema:'local-synthetic-rag-v1',algorithm:'unicode-keyword-overlap-v1',document_id:ref.document_id,version:'1',sha256:ref.sha256,matched:true,citations:[citation]};
test('source display requires a single current authorized persisted retrieval event',()=>{const rows=[{type:'rag.retrieved',payload}];assert.equal(ragEvidence(rows,false),null);assert.equal(ragEvidence(rows,true).citations[0].text,'abc');assert.equal(ragEvidence([...rows,...rows],true),null);for(const patch of [{sha256:'bad'},{algorithm:'vector'},{matched:false},{citations:[{...citation,index_digest:'c'.repeat(64)}]},{citations:[{...citation,chunk_id:'foreign'}]}])assert.equal(ragEvidence([{type:'rag.retrieved',payload:{...payload,...patch}}],true),null);});
test('no match stays explicit and contains no fabricated source',()=>{assert.deepEqual(ragEvidence([{type:'rag.retrieved',payload:{...payload,matched:false,citations:[]}}],true),{document_id:ref.document_id,version:'1',sha256:ref.sha256,matched:false,citations:[]});});

test('new search hints are complete, strict and preserve old keyword absence',()=>{
 const search={mode:'hybrid',vector_index_digest:'c'.repeat(64),rerank:true};
 const query={rag_document:ref.document_id,rag_version:'1',rag_sha256:ref.sha256,rag_top_k:'3',rag_mode:'hybrid',rag_vector_digest:search.vector_index_digest,rag_rerank:'true'};
 assert.deepEqual(ragHint(query),{...ref,search});
 for(const patch of [{rag_rerank:'1'},{rag_mode:['hybrid']},{rag_vector_digest:'invalid'}])assert.throws(()=>ragHint({...query,...patch}));
 for(const change of [null,{...search,rerank:'true'},{...search,extra:1}])assert.throws(()=>ragReference({...ref,search:change}));
 assert.deepEqual(applyRag({}, {...ref,search}).synthetic_rag,{...ref,search});
});
test('v2 persisted source stages reject duplicates, nonfinite scores, body and invalid rank',()=>{
 const search={mode:'hybrid',vector_index_digest:'c'.repeat(64),rerank:true};
 const row={chunk_id:ref.document_id+':0',ordinal:0,rank:1,score:0.5};
 const stages={bm25:[row],vector:[row],fusion:[row],rerank:[row]};
 const value={...payload,schema:'local-synthetic-rag-search-v2',algorithm:'bm25-cosine-rrf-rerank-v1',search,stages,pipeline_digest:'d'.repeat(64)};
 const parse=v=>ragEvidence([{type:'rag.retrieved',payload:v}],true);
 assert.equal(parse(value).search.mode,'hybrid');
 assert.equal(parse(value).stages.vector[0].score,0.5);
 for(const change of [{pipeline_digest:'invalid'},{stages:{vector:[row]}},{stages:{...stages,vector:[row,row]}},{stages:{...stages,vector:[{...row,score:Infinity}]}},{stages:{...stages,vector:[{...row,rank:2}]}},{stages:{...stages,vector:[{...row,text:'raw'}]}}])assert.equal(parse({...value,...change}),null);
});

test('pretrained hints bind all model manifests and never downgrade partial bindings',()=>{
 const neural={embedding_digest:'e'.repeat(64),reranker_digest:'f'.repeat(64)};
 const query={rag_document:ref.document_id,rag_version:'1',rag_sha256:ref.sha256,rag_top_k:'3',rag_mode:'hybrid',rag_vector_digest:'c'.repeat(64),rag_rerank:'true',rag_embedding_digest:neural.embedding_digest,rag_reranker_digest:neural.reranker_digest};
 assert.deepEqual(ragHint(query).search.neural,neural);
 assert.throws(()=>ragHint({...query,rag_reranker_digest:undefined}));
 assert.throws(()=>ragReference({...ref,search:{mode:'vector',vector_index_digest:'c'.repeat(64),rerank:false,neural:null}}));
 assert.throws(()=>ragDocument({...doc,neural_index_digest:'c'.repeat(64)}));
});
test('v3 source accepts negative neural logits only with matching model manifests',()=>{
 const neural={embedding_digest:'e'.repeat(64),reranker_digest:'f'.repeat(64)},search={mode:'hybrid',vector_index_digest:'c'.repeat(64),rerank:true,neural};
 const row={chunk_id:ref.document_id+':0',ordinal:0,rank:1,score:.5};
 const value={...payload,schema:'local-pretrained-rag-v3',algorithm:'pretrained-onnx-cosine-rrf-neural-rerank-v1',search,pipeline_digest:'d'.repeat(64),pipeline:{model_manifests:{embedding:{manifest_digest:neural.embedding_digest,model_id:'official/embedding',revision:'a'.repeat(40)},reranker:{manifest_digest:neural.reranker_digest,model_id:'official/reranker',revision:'b'.repeat(40)}}},stages:{bm25:[row],vector:[row],fusion:[row],rerank:[{...row,score:-1.5}]}};
 const parse=v=>ragEvidence([{type:'rag.retrieved',payload:v}],true);
 assert.equal(parse(value).stages.rerank[0].score,-1.5);
 assert.equal(parse({...value,search:{...search,neural:undefined}}),null);
 assert.equal(parse({...value,pipeline:{model_manifests:{}}}),null);
 assert.equal(parse({...value,stages:{...value.stages,vector:[{...row,score:-1}]}}),null);
});
