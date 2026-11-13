/** Independent HTTP-mocked page contracts: ACK must use a fresh matching baseline. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const button=(p,name)=>p.getByRole('button',{name,exact:true});
async function fixture(fn){
 const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));
 const page=await context.newPage();page.setDefaultTimeout(7000);const writes=[];let reads=0;
 let row={agent_id:'ack-race',version:'1',status:'draft',revision:2,tenant:'default',system_prompt:'original prompt',model_alias:'default-chat',harness:'mock',config:{presentation:{name:'original name',department:'synthetic',owner:'alice'},extension:{keep:true}},eval_run_ref:null,canary:{percent:0,allowlist:[]}};
 await page.route('**/console/agents',async route=>{
  const request=route.request();
  if(request.method()==='GET'){reads++;return route.fulfill({json:[row]});}
  const body=request.postDataJSON();writes.push(body);row={...row,...body,revision:3};return route.abort();
 });
 await page.route('**/console/agents/*/eval-gate',route=>route.fulfill({json:{mode:'formal'}}));
 try{await fn({page,writes,reads:()=>reads,changeRemote:()=>{row={...row,revision:4,system_prompt:'saved by another editor'};}});}finally{await context.close();}
}
test('Builder首次匹配后ACK前内容改变，重新读取并保留未知锁和本地编辑',()=>fixture(async({page,writes,reads,changeRemote})=>{
 await page.goto(profile.url+'/manage/builder?agent=ack-race&version=1');
 await page.waitForFunction(()=>document.querySelector('input[placeholder="例如：客户服务助理"]')?.value==='original name');
 await page.getByLabel('Agent 名称',{exact:true}).fill('my attempted name');
 for(let i=0;i<3;i++)await button(page,'下一步').click();await button(page,'保存草稿').click();
 await page.getByRole('region',{name:'草稿保存只读核对',exact:true}).waitFor();
 await button(page,'只读核对保存状态').click();await button(page,'确认采用已核对草稿并继续编辑').waitFor();
 const before=reads();changeRemote();await button(page,'确认采用已核对草稿并继续编辑').click();
 await page.getByText(/差异字段：system_prompt/).waitFor();assert.ok(reads()>before);assert.equal(writes.length,1);
 assert.equal(await button(page,'保存草稿').isDisabled(),true);assert.equal(await button(page,'确认采用已核对草稿并继续编辑').count(),0);
 await page.getByRole('button',{name:/1\s*基础信息/}).click();assert.equal(await page.getByLabel('Agent 名称',{exact:true}).inputValue(),'my attempted name');
 assert.equal(writes[0].expected_revision,2);
}));
test('高级编辑核对后ACK前内容改变，不用旧matched结果解除写锁',()=>fixture(async({page,writes,reads,changeRemote})=>{
 await page.goto(profile.url+'/manage/advanced-agent');await button(page,'编辑草稿').click();
 await page.getByLabel('系统提示词',{exact:true}).fill('my attempted prompt');await button(page,'仅保存草稿').click();
 await page.getByRole('region',{name:'写结果只读核对',exact:true}).waitFor();
 await button(page,'只读核对此次变更').click();await button(page,'已核对当前状态，结束本次操作').waitFor();
 const before=reads();changeRemote();await button(page,'已核对当前状态，结束本次操作').click();
 await page.getByRole('status').filter({hasText:'服务端草稿与原保存内容不一致'}).waitFor();assert.ok(reads()>before);assert.equal(writes.length,1);
 assert.equal(await button(page,'已核对当前状态，结束本次操作').count(),0);assert.equal(await button(page,'仅保存草稿').isDisabled(),true);
 assert.equal(await page.getByLabel('系统提示词',{exact:true}).inputValue(),'my attempted prompt');
 assert.equal(writes[0].expected_revision,2);
}));
