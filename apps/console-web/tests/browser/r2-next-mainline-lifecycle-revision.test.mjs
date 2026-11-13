/** Mock HTTP page contract, separate from actual two-page persistence evidence. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
test('高级草稿切换身份不能复用旧租户revision',async()=>{
 const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));
 const p=await context.newPage();const writes=[];
 const row={agent_id:'same',version:'1',revision:7,status:'draft',system_prompt:'old',model_alias:'default-chat',harness:'mock',config:{},eval_run_ref:null,canary:{percent:0,allowlist:[]}};
 await p.route('**/console/**',r=>{const path=new URL(r.request().url()).pathname;if(path==='/console/agents'&&r.request().method()==='POST'){writes.push(r.request().postDataJSON());return r.fulfill({status:201,json:{...row,revision:1}});}if(path==='/console/agents')return r.fulfill({json:[row]});if(path.endsWith('/eval-gate'))return r.fulfill({json:{mode:'development',allow_development_override:true}});return r.fulfill({json:{items:[]}});});
 try{await p.goto(profile.url+'/manage/advanced-agent');await p.getByRole('button',{name:'编辑草稿',exact:true}).click();await p.getByLabel('租户',{exact:true}).fill('second');await p.getByRole('button',{name:'应用开发身份',exact:true}).click();await p.getByLabel('Agent ID',{exact:true}).fill('same');await p.getByRole('button',{name:'仅保存草稿',exact:true}).click();await p.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();assert.equal(writes.length,1);assert.equal(writes[0].expected_revision,0);}finally{await context.close();}
});
