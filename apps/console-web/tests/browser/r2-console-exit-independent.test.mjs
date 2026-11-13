/** Independent HTTP page contract: keyboard cancellation cannot cancel an in-flight write. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const button=(page,name)=>page.getByRole('button',{name,exact:true});
test('独立：草稿登记在途时Escape不解锁或重投，响应丢失仍须只读恢复',async()=>{
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(7000);
 let release,arrive,writes=0;
 const held=new Promise(resolve=>release=resolve),arrived=new Promise(resolve=>arrive=resolve);
 const row={agent_id:'independent-focus',version:'1',status:'draft',revision:1,system_prompt:'公开合成人设',model_alias:'mock',harness:'mock',config:{tools:[]},canary:{percent:0,allowlist:[]},eval_run_ref:null};
 await page.route('**/v1/workbench/identity',route=>route.fulfill({json:{protocol:'workbench-v1',auth_method:'user',subject:'human:alice',tenant_id:'default'}}));
 await page.route('**/console/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(request.method()==='POST'){writes++;arrive();await held;return route.abort('failed');}
  if(path==='/console/agents')return route.fulfill({json:[row]});
  if(path.endsWith('/debug-readiness'))return route.fulfill({json:{agent_id:row.agent_id,version:'1',config_digest:'a'.repeat(64)}});
  if(path==='/console/draft-debug/attempts')return route.fulfill({json:{protocol:'isolated-draft-debug-v1',active:null,other_workbench_active:false}});
  return route.fulfill({status:404});
 });
 try{
  await page.goto(profile.url+'/manage/draft-debug?agent=independent-focus&version=1');
  await page.getByLabel('草稿调试用户令牌',{exact:true}).fill('synthetic-owner');await button(page,'核对调试用户身份').click();await button(page,'读取草稿快照').click();
  await page.getByRole('checkbox',{name:'确认仅使用本机Mock替身，源模型配置不被实际调用',exact:true}).check();
  await button(page,'登记草稿试跑（尚未执行）').click();
  const panel=page.getByRole('alertdialog',{name:'草稿调试操作确认',exact:true});await panel.waitFor();
  await button(page,'确认本次草稿调试操作').click();await arrived;
  await panel.press('Escape');assert.equal(await panel.count(),1);assert.equal(await button(page,'取消本次确认').isDisabled(),true);assert.equal(await button(page,'确认本次草稿调试操作').isDisabled(),true);assert.equal(writes,1);
  release();await page.getByRole('alert').filter({hasText:'Failed to fetch'}).waitFor();
  assert.equal(await panel.count(),0);assert.equal(await button(page,'登记草稿试跑（尚未执行）').isDisabled(),true);assert.equal(writes,1);
  await button(page,'读取当前用户调试账本').waitFor();
 }finally{release();await context.close();}
});
