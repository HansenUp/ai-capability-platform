import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {parseRagIdentity,parseRagDocument,parseRagChunks,parseRagSearch,ragMountHref,sameRagAccess,definiteRagRejection,decodeRagFile}=await import(moduleUrl(new URL('../src/rag-knowledge.ts',import.meta.url)));
const id='01345678-1234-4234-8234-123456789abc',sha='a'.repeat(64),doc={document_id:id,version:'1',filename:'合成.txt',sha256:sha,content_sha256:'b'.repeat(64),parser_version:'synthetic-txt-char512-overlap64-v1',status:'indexed',synthetic:true,chunk_count:1,byte_length:9};
const chunk={chunk_id:id+':0',ordinal:0,start:0,end:3,text:'知识库',sha256:'c'.repeat(64)};
const response={schema:'local-synthetic-rag-v1',algorithm:'unicode-keyword-overlap-v1',document_id:id,version:'1',sha256:sha,query_sha256:'d'.repeat(64),answer_sha256:'e'.repeat(64),matched:true,answer:'根据本地合成文档：\n[1] 知识库',citations:[{...chunk,document_id:id,filename:'合成.txt',version:'1',index_digest:sha,chunk_sha256:chunk.sha256}]};
test('knowledge identity requires signed human and scope digest',()=>{assert.equal(parseRagIdentity({protocol:'workbench-v1',auth_method:'user',scope_id:sha,tenant_id:'t',subject:'human:alice'}).subject,'human:alice');for(const patch of [{auth_method:'service'},{subject:'service:robot'},{scope_id:'bad'}])assert.throws(()=>parseRagIdentity({protocol:'workbench-v1',auth_method:'user',scope_id:sha,tenant_id:'t',subject:'human:alice',...patch}));});
test('fixed indexed document validates synthetic scope and bounds',()=>{assert.deepEqual(parseRagDocument(doc),doc);for(const patch of [{synthetic:false},{version:'latest'},{sha256:'alias'},{byte_length:65537},{chunk_count:0},{status:'queued'}])assert.throws(()=>parseRagDocument({...doc,...patch}));});
test('chunk parser binds actual selected document/index and Unicode offsets',()=>{assert.deepEqual(parseRagChunks({document:doc,items:[chunk]},doc),[chunk]);assert.throws(()=>parseRagChunks({document:{...doc,sha256:'f'.repeat(64)},items:[chunk]},doc));assert.throws(()=>parseRagChunks({document:doc,items:[{...chunk,end:4}]},doc));assert.throws(()=>parseRagChunks({document:doc,items:[{...chunk,ordinal:2}]},doc));});
test('search parser rejects foreign or nonindexed citations and invented match state',()=>{assert.deepEqual(parseRagSearch(response,doc),response);for(const patch of [{algorithm:'vector'},{document_id:'other'},{matched:false},{citations:[{...response.citations[0],index_digest:'f'.repeat(64)}]},{citations:[{...response.citations[0],chunk_id:id+':4'}]}])assert.throws(()=>parseRagSearch({...response,...patch},doc));assert.equal(parseRagSearch({...response,answer:'无匹配',matched:false,citations:[]},doc).matched,false);});
test('resource handoff contains only immutable identifiers, never document body or token',()=>{const url=new URL(ragMountHref(doc),'http://localhost');assert.equal(url.pathname,'/manage/builder');assert.deepEqual([...url.searchParams.keys()],['rag_document','rag_version','rag_sha256','rag_top_k']);assert.equal(url.searchParams.get('rag_document'),id);assert.equal(url.searchParams.get('rag_sha256'),sha);});
test('unknown ACL readback requires exact full intended access, including inactive state',()=>{const wanted={active:false,subjects:['human:b','human:a'],groups:[],roles:['r']};assert.equal(sameRagAccess({...wanted,subjects:['human:a','human:b']},wanted),true);assert.equal(sameRagAccess({...wanted,active:true},wanted),false);assert.equal(sameRagAccess({...wanted,roles:[]},wanted),false);assert.equal(sameRagAccess({...wanted,subjects:['human:a']},wanted),false);});
test('server uncertainty cannot unlock writes',()=>{for(const status of [408,429,500,502,503,504])assert.equal(definiteRagRejection(status),false);for(const status of [400,401,403,404,409,422])assert.equal(definiteRagRejection(status),true);});
function file(name,bytes){return {name,size:bytes.byteLength,arrayBuffer:async()=>bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength)};}
test('file decoder enforces actual UTF8, TXT and bounded nonempty content',async()=>{assert.equal(await decodeRagFile(file('synthetic.txt',new TextEncoder().encode('合成文档'))),'合成文档');for(const value of [file('fake.pdf',new TextEncoder().encode('text')),file('bad.txt',new Uint8Array([255])),file('blank.txt',new TextEncoder().encode(' ')),file('null.txt',new Uint8Array([65,0])),file('huge.txt',new Uint8Array(65537))])await assert.rejects(decodeRagFile(value));});

test('vector metadata is fixed and v2 handoff carries only explicit search hints',()=>{
 const indexed={...doc,vector_index_digest:'f'.repeat(64),embedding_model:'synthetic-feature-hash256-concepts-v1',embedding_dimensions:256};
 assert.equal(parseRagDocument(indexed).embedding_dimensions,256);for(const patch of [{embedding_model:'unverified'},{embedding_dimensions:1536},{vector_index_digest:'bad'}])assert.throws(()=>parseRagDocument({...indexed,...patch}));
 const url=new URL(ragMountHref(indexed,{mode:'hybrid',rerank:true}),'http://localhost');assert.equal(url.searchParams.get('rag_mode'),'hybrid');assert.equal(url.searchParams.get('rag_rerank'),'true');assert.equal(url.searchParams.get('rag_vector_digest'),indexed.vector_index_digest);assert.throws(()=>ragMountHref(doc,{mode:'vector',rerank:false}));
});
test('v2 stage results bind chosen mode/index and reject rank, score, body and stale-mode claims',()=>{
 const indexed={...doc,vector_index_digest:'f'.repeat(64),embedding_model:'synthetic-feature-hash256-concepts-v1',embedding_dimensions:256};
 const row={chunk_id:id+':0',ordinal:0,rank:1,score:0.5};const options={mode:'hybrid',rerank:true};
 const actual={...response,schema:'local-synthetic-rag-search-v2',algorithm:'bm25-cosine-rrf-rerank-v1',search:{...options,vector_index_digest:indexed.vector_index_digest},pipeline:{version:'synthetic-rag-ranking-v2'},pipeline_digest:sha,stages:{bm25:[row],vector:[row],fusion:[row],rerank:[row]}};
 assert.equal(parseRagSearch(actual,indexed,options).stages.rerank[0].rank,1);
 for(const patch of [{search:{...actual.search,mode:'vector'}},{search:{...actual.search,vector_index_digest:sha}},{stages:{...actual.stages,vector:[{...row,score:NaN}]}},{stages:{...actual.stages,vector:[{...row,rank:2}]}},{stages:{...actual.stages,vector:[{...row,text:'hidden source'}]}}])assert.throws(()=>parseRagSearch({...actual,...patch},indexed,options));
 assert.throws(()=>parseRagSearch(actual,indexed,{mode:'vector',rerank:true}));assert.throws(()=>parseRagSearch(response,indexed,options));
});

test('pretrained handoff binds both manifests and a distinct immutable index, never silently downgrades',()=>{
 const neural={...doc,neural_index_digest:'1'.repeat(64),embedding_manifest_digest:'2'.repeat(64),reranker_manifest_digest:'3'.repeat(64)};
 assert.equal(parseRagDocument(neural).neural_index_digest,neural.neural_index_digest);
 const href=new URL(ragMountHref(neural,{mode:'hybrid',rerank:true,source:'pretrained'}),'http://localhost');assert.equal(href.searchParams.get('rag_vector_digest'),neural.neural_index_digest);assert.equal(href.searchParams.get('rag_embedding_digest'),neural.embedding_manifest_digest);assert.equal(href.searchParams.get('rag_reranker_digest'),neural.reranker_manifest_digest);
 assert.throws(()=>ragMountHref(neural,{mode:'keyword',rerank:false,source:'pretrained'}));assert.throws(()=>ragMountHref(doc,{mode:'vector',rerank:false,source:'pretrained'}));assert.throws(()=>parseRagDocument({...neural,reranker_manifest_digest:'bad'}));
});
test('v3 accepts raw negative neural logits only in rerank stage and binds exact model digests',()=>{
 const neural={...doc,neural_index_digest:'1'.repeat(64),embedding_manifest_digest:'2'.repeat(64),reranker_manifest_digest:'3'.repeat(64)},options={mode:'hybrid',rerank:true,source:'pretrained'},row={chunk_id:id+':0',ordinal:0,rank:1,score:0.5};
 const actual={...response,schema:'local-pretrained-rag-v3',algorithm:'pretrained-onnx-cosine-rrf-neural-rerank-v1',search:{mode:'hybrid',rerank:true,vector_index_digest:neural.neural_index_digest,neural:{embedding_digest:neural.embedding_manifest_digest,reranker_digest:neural.reranker_manifest_digest}},pipeline:{},pipeline_digest:sha,stages:{bm25:[row],vector:[row],fusion:[row],rerank:[{...row,score:-7}]}};
 assert.equal(parseRagSearch(actual,neural,options).stages.rerank[0].score,-7);
 for(const patch of [{search:{...actual.search,neural:{...actual.search.neural,embedding_digest:sha}}},{stages:{...actual.stages,rerank:[{...row,score:NaN}]}},{stages:{...actual.stages,vector:[{...row,score:-1}]}}])assert.throws(()=>parseRagSearch({...actual,...patch},neural,options));
 assert.throws(()=>parseRagSearch(actual,neural,{mode:'hybrid',rerank:true}));
});
test('pretrained catalog projects fixed public descriptors, excludes supplied local paths',async()=>{
 const {parseRagModelCatalog}=await import(moduleUrl(new URL('../src/rag-knowledge.ts',import.meta.url)));
 const spec={model_id:'official/test',revision:'a'.repeat(40),manifest_digest:sha,max_length:128,path:'/private/models',files:{'weight.onnx':{sha256:sha}}};const result=parseRagModelCatalog({protocol:'local-pretrained-rag-models-v1',available:false,embedding:spec,reranker:{...spec,max_length:512}});assert.equal(result.available,false);assert.equal(result.embedding.path,undefined);assert.equal(result.embedding.files,undefined);assert.throws(()=>parseRagModelCatalog({protocol:'local-pretrained-rag-models-v1',available:true,embedding:{...spec,revision:'main'},reranker:spec}));
});
