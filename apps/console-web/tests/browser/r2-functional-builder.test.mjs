import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const row=id=>({agent_id:id,version:'1',status:'draft',system_prompt:'已保存人设',model_alias:'default-chat',harness:'mock',config:{presentation:{name:id,department:'研发',owner:'alice'},extension:{keep:id}},eval_run_ref:null,canary:{percent:0,allowlist:[]}});
async function fixture(fn){const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));const page=await context.newPage();page.setDefaultTimeout(7000);let writes=0,denied=false;await page.route('**/console/agents',route=>{if(route.request().method()!=='GET'){writes++;return route.fulfill({status:500});}return denied?route.fulfill({status:403,json:{detail:'denied'}}):route.fulfill({json:[row('first'),row('second')]});});try{await page.goto(profile.url+'/manage/builder?agent=first&version=1');await page.waitForFunction(()=>document.querySelector('input[placeholder="例如：客户服务助理"]')?.value==='first');await fn(page,()=>writes,()=>denied=true);}finally{await context.close();}}
// Router invocation is confined to this mocked page contract: it simulates a reused-route
// navigation, and is not evidence for a real UI business workflow.
const changeTarget=(page,id)=>page.evaluate(id=>document.querySelector('#app').__vue_app__.config.globalProperties.$router.push({path:'/manage/builder',query:{agent:id,version:'1'}}),id);
test('同组件切换Agent版本须确认未保存编辑，并重新读取目标而不串用旧表单',()=>fixture(async(page,writes)=>{
 await page.getByLabel('Agent 名称',{exact:true}).fill('未保存改名');page.once('dialog',dialog=>dialog.dismiss());await changeTarget(page,'second');assert.equal(await page.getByLabel('Agent 名称',{exact:true}).inputValue(),'未保存改名');assert.match(page.url(),/agent=first/);
 page.once('dialog',dialog=>dialog.accept());await changeTarget(page,'second');await page.waitForFunction(()=>document.querySelector('input[placeholder="例如：客户服务助理"]')?.value==='second');assert.equal(await page.getByLabel('Agent ID',{exact:true}).inputValue(),'second');assert.equal(await page.getByText('有未保存改动',{exact:true}).count(),0);assert.equal(writes(),0);
}));
test('放弃改动显式确认，读回保存基线且不发写请求',()=>fixture(async(page,writes)=>{
 await page.getByLabel('Agent 名称',{exact:true}).fill('未保存改名');page.once('dialog',dialog=>dialog.dismiss());await page.getByRole('button',{name:'放弃改动并重新读取',exact:true}).click();assert.equal(await page.getByLabel('Agent 名称',{exact:true}).inputValue(),'未保存改名');
 page.once('dialog',dialog=>dialog.accept());await page.getByRole('button',{name:'放弃改动并重新读取',exact:true}).click();await page.waitForFunction(()=>document.querySelector('input[placeholder="例如：客户服务助理"]')?.value==='first');assert.equal(await page.getByText('有未保存改动',{exact:true}).count(),0);assert.equal(writes(),0);
}));
test('切换目标后授权读取被拒，清空旧配置并禁用保存',()=>fixture(async(page,writes,deny)=>{
 deny();await changeTarget(page,'second');await page.getByRole('heading',{name:'当前身份未取得读取权限',exact:true}).waitFor();assert.equal(await page.getByLabel('Agent 名称',{exact:true}).inputValue(),'');assert.equal(await page.getByRole('button',{name:'下一步',exact:true}).isDisabled(),true);assert.equal(await page.getByRole('link',{name:'调试此已保存草稿',exact:true}).count(),0);assert.equal(writes(),0);
}));
