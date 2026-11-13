/** Independent routed permission/unknown-state contracts; not a real business journey. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;
before(async()=>engine=await browser());after(async()=>engine?.close());
const id='12345678-1234-1234-1234-123456789abc';
const identity={protocol:'workbench-v1',auth_method:'user',scope_id:'a'.repeat(64),tenant_id:'synthetic',subject:'human:alice'};
const doc={document_id:id,version:'1',filename:'synthetic.txt',sha256:'b'.repeat(64),content_sha256:'c'.repeat(64),parser_version:'synthetic-txt-char512-overlap64-v1',status:'indexed',synthetic:true,chunk_count:1,byte_length:9};
const button=(p,name)=>p.getByRole('button',{name,exact:true});
async function fixture(fn){const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6500);let current=identity,writes=0;
 await page.route('**/v1/workbench/identity',r=>r.fulfill({json:current}));
 await page.route('**/v1/rag/**',async r=>{const path=new URL(r.request().url()).pathname,method=r.request().method();if(method!=='GET'){writes++;return r.abort('failed');}if(path.includes('/by-request/'))return r.fulfill({status:404,json:{detail:'unavailable'}});if(path.endsWith('/access'))return r.fulfill({json:{document_id:id,active:true,subjects:['human:alice'],groups:[],roles:[]}});return r.fulfill({json:{items:[doc],complete:false}});});
 try{await page.goto(profile.url+'/manage/knowledge');await page.getByLabel('RAG用户访问令牌',{exact:true}).fill('signed-alice');await button(page,'应用知识库身份').click();await page.getByRole('status').filter({hasText:'知识库身份已核验'}).waitFor();await fn({page,writes:()=>writes,setIdentity:v=>current=v});}finally{await context.close();}}
test('unknown upload survives identity changes and404 recovery never unlocks or repeats upload',()=>fixture(async({page,writes,setIdentity})=>{
 await page.getByLabel('合成TXT文档',{exact:true}).setInputFiles({name:'synthetic.txt',mimeType:'text/plain',buffer:Buffer.from('SYNTHETIC DATA')});
 await page.getByRole('checkbox',{name:'我确认仅上传本地合成文档',exact:true}).check();await button(page,'上传并解析索引').click();await page.getByRole('heading',{name:'变更回执待核对',exact:true}).waitFor();assert.equal(writes(),1);
 setIdentity({...identity,scope_id:'d'.repeat(64),subject:'human:bob'});await page.getByLabel('RAG用户访问令牌',{exact:true}).fill('signed-bob');await button(page,'应用知识库身份').click();await page.getByText('synthetic · human:bob',{exact:true}).waitFor();assert.equal(await button(page,'只读核对知识库原请求').count(),0);assert.ok(await button(page,'上传并解析索引').isDisabled());
 setIdentity(identity);await page.getByLabel('RAG用户访问令牌',{exact:true}).fill('signed-alice');await button(page,'应用知识库身份').click();await button(page,'只读核对知识库原请求').click();await page.getByRole('alert').filter({hasText:'HTTP 404'}).waitFor();assert.ok(await button(page,'本人确认知识库回执收口').isDisabled());assert.ok(await button(page,'上传并解析索引').isDisabled());assert.equal(writes(),1);
}));
test('owner ACL read qualification is revoked when management document changes',()=>fixture(async({page,writes})=>{
 await page.getByLabel('管理文档ID',{exact:true}).fill(id);await button(page,'读取本人文档授权').click();await page.getByRole('status').filter({hasText:'已读取本人管理的当前文档授权'}).waitFor();assert.equal(await button(page,'保存文档授权').isDisabled(),false);
 await page.getByLabel('管理文档ID',{exact:true}).fill('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa');assert.ok(await button(page,'保存文档授权').isDisabled());assert.equal(writes(),0);
}));
test('a failed authorized source reread removes previous mount handoff',()=>fixture(async({page})=>{
 await button(page,'读取授权文档').click();await button(page,'synthetic.txt').click();assert.equal(await page.getByRole('link',{name:'前往Agent配置并挂载',exact:true}).count(),0);
 await page.route('**/v1/rag/documents/'+id+'/chunks',r=>r.fulfill({json:{document:doc,items:[{chunk_id:id+':0',ordinal:0,start:0,end:9,text:'SYNTHETIC',sha256:'e'.repeat(64)}]}}));await button(page,'读取解析片段').click();await page.getByRole('link',{name:'前往Agent配置并挂载',exact:true}).waitFor();
 await page.route('**/v1/rag/documents/'+id+'/chunks',r=>r.fulfill({status:404,json:{detail:'revoked'}}));await button(page,'读取解析片段').click();await page.getByRole('alert').filter({hasText:'HTTP 404'}).waitFor();assert.equal(await page.getByRole('link',{name:'前往Agent配置并挂载',exact:true}).count(),0);assert.equal(await page.getByRole('region',{name:'知识检索结果',exact:true}).count(),0);
}));
