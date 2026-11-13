/** Routed contracts only: real pretrained inference is separately verified by mainline tests. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const id='12345678-1234-1234-1234-123456789abc',sha='a'.repeat(64);
const identity={protocol:'workbench-v1',auth_method:'user',scope_id:'b'.repeat(64),tenant_id:'synthetic',subject:'human:alice'};
const doc={document_id:id,version:'1',filename:'synthetic.txt',sha256:sha,content_sha256:'c'.repeat(64),parser_version:'synthetic-txt-char512-overlap64-v1',status:'indexed',synthetic:true,chunk_count:1,byte_length:9};
const indexed={...doc,vector_index_digest:'d'.repeat(64),embedding_model:'synthetic-feature-hash256-concepts-v1',embedding_dimensions:256};
const row={chunk_id:id+':0',ordinal:0,rank:1,score:0.8};
const citation={document_id:id,version:'1',filename:'synthetic.txt',index_digest:sha,chunk_id:id+':0',ordinal:0,chunk_sha256:'e'.repeat(64),text:'SYNTHETIC',start:0,end:9};
const result={schema:'local-synthetic-rag-search-v2',algorithm:'bm25-cosine-rrf-rerank-v1',document_id:id,version:'1',sha256:sha,query_sha256:'f'.repeat(64),answer_sha256:'f'.repeat(64),answer:'SYNTHETIC',matched:true,search:{mode:'hybrid',vector_index_digest:indexed.vector_index_digest,rerank:true},pipeline:{version:'synthetic-rag-ranking-v2'},pipeline_digest:'f'.repeat(64),stages:{bm25:[row],vector:[row],fusion:[row],rerank:[row]},citations:[citation]};
const button=(p,name)=>p.getByRole('button',{name,exact:true});
async function scenario(fn){const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6500);await page.route('**/v1/workbench/identity',r=>r.fulfill({json:identity}));try{await page.goto(profile.url+'/manage/knowledge');await page.getByLabel('RAG用户访问令牌',{exact:true}).fill('signed-alice');await button(page,'应用知识库身份').click();await page.getByRole('status').filter({hasText:'知识库身份已核验'}).waitFor();await fn(page);}finally{await context.close();}}

const model={model_id:'official/model',revision:'a'.repeat(40),manifest_digest:'1'.repeat(64),max_length:128};
const catalog={protocol:'local-pretrained-rag-models-v1',available:true,embedding:model,reranker:{...model,manifest_digest:'2'.repeat(64),max_length:512}};
const neural={...indexed,neural_index_digest:'3'.repeat(64),embedding_manifest_digest:'1'.repeat(64),reranker_manifest_digest:'2'.repeat(64)};
const neuralResult={...result,schema:'local-pretrained-rag-v3',algorithm:'pretrained-onnx-cosine-rrf-neural-rerank-v1',search:{mode:'hybrid',rerank:true,vector_index_digest:neural.neural_index_digest,neural:{embedding_digest:neural.embedding_manifest_digest,reranker_digest:neural.reranker_manifest_digest}},stages:{...result.stages,rerank:[{...row,score:-6.25}]}};
test('pretrained scope displays negative raw logits and carries both immutable model hints',()=>scenario(async page=>{
 await page.route('**/v1/rag/documents',r=>r.fulfill({json:{items:[neural],complete:false}}));await page.route('**/v1/rag/search',route=>{assert.deepEqual(route.request().postDataJSON().config.synthetic_rag.search,neuralResult.search);return route.fulfill({json:neuralResult});});
 await button(page,'读取授权文档').click();await button(page,'synthetic.txt').click();await page.getByLabel('检索模型来源',{exact:true}).selectOption('pretrained');await page.getByLabel('检索模式',{exact:true}).selectOption('hybrid');await page.getByLabel('启用神经重排',{exact:true}).check();await page.getByLabel('检索问题',{exact:true}).fill('SYNTHETIC');await button(page,'检索知识').click();const stages=page.getByRole('region',{name:'检索各阶段结果',exact:true});await stages.getByRole('heading',{name:'神经重排阶段',exact:true}).waitFor();await stages.getByRole('cell',{name:'-6.25',exact:true}).waitFor();
 const link=page.getByRole('link',{name:'前往Agent配置并挂载',exact:true});assert.match(await link.getAttribute('href'),/rag_embedding_digest=/);assert.match(await link.getAttribute('href'),/rag_reranker_digest=/);await page.getByLabel('检索模型来源',{exact:true}).selectOption('synthetic');assert.equal(await stages.count(),0);assert.equal(await link.count(),0);
}));
test('unknown pretrained index build never replays or unlocks when the original document is unavailable',()=>scenario(async page=>{
 let writes=0;await page.route('**/v1/rag/documents',r=>r.fulfill({json:{items:[indexed],complete:false}}));await page.route('**/v1/rag/models',r=>r.fulfill({json:catalog}));await page.route('**/v1/rag/documents/'+id+'/neural-index',r=>{writes++;return r.abort('failed');});await page.route('**/v1/rag/documents/'+id,r=>r.fulfill({status:404,json:{detail:'unavailable'}}));
 await button(page,'读取授权文档').click();await button(page,'synthetic.txt').click();await button(page,'读取本地预训练模型').click();await page.getByRole('status').filter({hasText:'本地预训练模型可用'}).waitFor();await button(page,'显式构建预训练索引').click();await page.getByRole('heading',{name:'变更回执待核对',exact:true}).waitFor();assert.equal(writes,1);await button(page,'只读核对知识库原请求').click();await page.getByRole('alert').filter({hasText:'HTTP 404'}).waitFor();assert.ok(await button(page,'本人确认知识库回执收口').isDisabled());assert.ok(await button(page,'上传并解析索引').isDisabled());assert.equal(writes,1);
}));
