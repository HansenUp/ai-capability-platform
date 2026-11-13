/** Independent UI contract: identity changes cannot reuse a prior editor revision. HTTP mocks. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
test('生命周期切换身份后手填相同目标必须create-only，不能复用旧主体revision',async()=>{
 const context=await engine.newContext();
 await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));
 const page=await context.newPage();page.setDefaultTimeout(7000);
 const row={agent_id:'same-id',version:'1',status:'draft',revision:7,system_prompt:'old',model_alias:'default-chat',harness:'mock',config:{},eval_run_ref:null,canary:{percent:0,allowlist:[]}};
 const writes=[];
 await page.route('**/console/agents',route=>{
  const request=route.request();
  if(request.method()==='GET')return route.fulfill({json:request.headers()['x-console-tenant']==='default'?[row]:[]});
  writes.push({body:request.postDataJSON(),tenant:request.headers()['x-console-tenant']});
  return route.fulfill({status:201,json:{...row,...request.postDataJSON(),revision:1}});
 });
 try{
  await page.goto(profile.url+'/manage/advanced-agent');
  await page.getByRole('button',{name:'编辑草稿',exact:true}).click();
  await page.getByLabel('Agent ID',{exact:true}).waitFor();
  assert.equal(await page.getByLabel('Agent ID',{exact:true}).inputValue(),'same-id');
  await page.getByLabel('租户',{exact:true}).fill('other-tenant');
  await page.getByRole('button',{name:'应用开发身份',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('input[maxlength="64"]')?.value==='other-tenant');
  await page.getByLabel('Agent ID',{exact:true}).fill('same-id');
  await page.getByLabel('系统提示词',{exact:true}).fill('own new content');
  await page.getByRole('button',{name:'仅保存草稿',exact:true}).click();
  await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
  assert.equal(writes.length,1);assert.equal(writes[0].tenant,'other-tenant');assert.equal(writes[0].body.expected_revision,0);
 }finally{await context.close();}
});
