/** Routed page contracts for chosen search scope and unknown vector-index writes. */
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
test('changing search mode revokes old stages and mount hint until actual requery',()=>scenario(async page=>{
 await page.route('**/v1/rag/documents',r=>r.fulfill({json:{items:[indexed],complete:false}}));await page.route('**/v1/rag/search',r=>r.fulfill({json:result}));
 await button(page,'读取授权文档').click();await button(page,'synthetic.txt').click();await page.getByLabel('检索模式',{exact:true}).selectOption('hybrid');await page.getByLabel('启用规则重排',{exact:true}).check();await page.getByLabel('检索问题',{exact:true}).fill('SYNTHETIC');await button(page,'检索知识').click();await page.getByRole('region',{name:'检索各阶段结果',exact:true}).waitFor();
 const link=page.getByRole('link',{name:'前往Agent配置并挂载',exact:true});assert.match(await link.getAttribute('href'),/rag_mode=hybrid/);assert.match(await link.getAttribute('href'),/rag_rerank=true/);
 await page.getByLabel('检索模式',{exact:true}).selectOption('vector');assert.equal(await page.getByRole('region',{name:'检索各阶段结果',exact:true}).count(),0);assert.equal(await link.count(),0);
}));
test('unknown vector backfill404 readback keeps write lock and never replays the write',()=>scenario(async page=>{
 let writes=0;await page.route('**/v1/rag/documents',r=>r.fulfill({json:{items:[doc],complete:false}}));await page.route('**/v1/rag/documents/'+id+'/vector-index',r=>{writes++;return r.abort('failed');});await page.route('**/v1/rag/documents/'+id,r=>r.fulfill({status:404,json:{detail:'unavailable'}}));
 await button(page,'读取授权文档').click();await button(page,'synthetic.txt').click();await button(page,'显式补建向量索引').click();await page.getByRole('heading',{name:'变更回执待核对',exact:true}).waitFor();assert.equal(writes,1);await button(page,'只读核对知识库原请求').click();await page.getByRole('alert').filter({hasText:'HTTP 404'}).waitFor();assert.ok(await button(page,'本人确认知识库回执收口').isDisabled());assert.ok(await button(page,'上传并解析索引').isDisabled());assert.equal(writes,1);
}));
test('a late search response cannot restore sources after the query changes, even programmatically while busy',()=>scenario(async page=>{
 await page.route('**/v1/rag/documents',r=>r.fulfill({json:{items:[indexed],complete:false}}));
 let resolveRequested;const requested=new Promise(resolve=>resolveRequested=resolve);await page.route('**/v1/rag/search',route=>{resolveRequested(route);});
 await button(page,'读取授权文档').click();await button(page,'synthetic.txt').click();await page.getByLabel('检索模式',{exact:true}).selectOption('hybrid');await page.getByLabel('启用规则重排',{exact:true}).check();
 const input=page.getByLabel('检索问题',{exact:true});await input.fill('SYNTHETIC');await button(page,'检索知识').click();const route=await requested;assert.equal(route.request().postDataJSON().query,'SYNTHETIC');assert.ok(await input.isDisabled());
 // A programmatic DOM edit deliberately bypasses the disabled control to test response scope binding.
 await input.evaluate(el=>{el.value='CHANGED_QUERY';el.dispatchEvent(new Event('input',{bubbles:true}));});await route.fulfill({json:result});
 await page.getByRole('status').filter({hasText:'检索条件已变化，已丢弃旧结果'}).waitFor();assert.equal(await input.inputValue(),'CHANGED_QUERY');assert.equal(await page.getByRole('region',{name:'检索各阶段结果',exact:true}).count(),0);assert.equal(await page.getByRole('region',{name:'知识检索结果',exact:true}).count(),0);assert.equal(await page.getByRole('link',{name:'前往Agent配置并挂载',exact:true}).count(),0);
}));
