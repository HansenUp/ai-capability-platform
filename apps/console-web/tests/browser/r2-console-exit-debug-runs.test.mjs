/** HTTP-mocked product page contracts; execution and backend permissions are verified separately. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const button=(page,name)=>page.getByRole('button',{name,exact:true});
async function screenshot(page,name){const dir=process.env.R2_CONSOLE_EXIT_EVIDENCE;if(!dir)return;await mkdir(dir,{recursive:true});await page.screenshot({path:join(dir,name+'.png'),fullPage:false});}
const version={agent_id:'exit-draft',version:'1',status:'draft',system_prompt:'合成调试',model_alias:'mock',harness:'mock',config:{tools:['echo']},canary:{percent:0,allowlist:[]},eval_run_ref:null};
test('草稿调试写前确认可由键盘定位，Escape返回原按钮且零写入',async()=>{
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(7000);const writes=[];
 await page.route('**/v1/workbench/identity',route=>route.fulfill({json:{protocol:'workbench-v1',auth_method:'user',subject:'human:alice',tenant_id:'default'}}));
 await page.route('**/console/**',route=>{const req=route.request(),path=new URL(req.url()).pathname;if(req.method()!=='GET'){writes.push(path);return route.fulfill({status:500});}if(path==='/console/agents')return route.fulfill({json:[version]});if(path.endsWith('/debug-readiness'))return route.fulfill({json:{agent_id:version.agent_id,version:'1',config_digest:'a'.repeat(64)}});if(path==='/console/draft-debug/attempts')return route.fulfill({json:{protocol:'isolated-draft-debug-v1',active:null,other_workbench_active:false}});return route.fulfill({status:404});});
 try{
  await page.goto(profile.url+'/manage/draft-debug?agent=exit-draft&version=1');assert.equal(writes.length,0);
  await page.getByLabel('草稿调试用户令牌',{exact:true}).fill('synthetic-owner');await button(page,'核对调试用户身份').click();await button(page,'读取草稿快照').click();await page.getByRole('checkbox',{name:'确认仅使用本机Mock替身，源模型配置不被实际调用',exact:true}).check();
  const trigger=button(page,'登记草稿试跑（尚未执行）');await trigger.focus();await page.keyboard.press('Enter');
  const confirmation=page.getByRole('alertdialog',{name:'草稿调试操作确认',exact:true});await confirmation.waitFor();assert.equal(await confirmation.evaluate(el=>document.activeElement===el),true);assert.deepEqual(writes,[]);await screenshot(page,'draft-confirm-keyboard');
  await page.keyboard.press('Escape');await confirmation.waitFor({state:'detached'});assert.equal(await trigger.evaluate(el=>document.activeElement===el),true);assert.deepEqual(writes,[]);
 }finally{await context.close();}
});
const run={run_id:'run_exit_diagnostics',agent_id:'exit-agent',agent_version:'1',subject:'human:alice',tenant_id:'default',state:'working',last_seq:1,created_at:'2026-11-07T00:00:00Z',updated_at:'2026-11-07T00:00:00Z',mode:'async',elapsed_ms:null};
const diagnostic={run_id:run.run_id,last_seq:1,state:'working',mode:'async',elapsed_ms:null,tokens:null,cost:null,state_path:['submitted','working'],checkpoints:[{seq:1,type:'run.created',ts:run.created_at,restorable:false,restore_policy:'latest_log_replay_only'}],event_scan_complete:true,lease_epoch:1,fault_drill:{status:'not_executed_by_this_read',takeover_evidence:false,kill_within_60s_verified:false}};
async function runsFixture(action){const context=await engine.newContext({viewport:{width:390,height:844}}),page=await context.newPage();page.setDefaultTimeout(7000);const writes=[];let denied=false;
 await page.route('**/v1/**',route=>{const req=route.request(),path=new URL(req.url()).pathname;if(req.method()!=='GET'){writes.push(path);return route.fulfill({status:500});}if(denied)return route.fulfill({status:403,json:{detail:'revoked'}});if(path.endsWith('/inspector'))return route.fulfill({json:diagnostic});if(path.endsWith('/events'))return route.fulfill({json:[{run_id:run.run_id,seq:1,type:'run.created',ts:run.created_at,payload:{agent_id:run.agent_id}}]});if(path==='/v1/runs/'+run.run_id)return route.fulfill({json:run});return route.fulfill({status:404});});
 try{await page.goto(profile.url+'/manage/runs');await page.getByLabel('访问令牌',{exact:true}).fill('synthetic-owner');await button(page,'应用读取身份并清空旧数据').click();await page.getByLabel('Run ID',{exact:true}).fill(run.run_id);await button(page,'读取指定 Run').click();await button(page,'读取检查点与运行诊断').click();await page.getByRole('region',{name:'Run检查点与状态路径',exact:true}).waitFor();await action({page,writes,revoke:()=>denied=true});}finally{await context.close();}}
test('窄屏检查点表局部横向滚动可键盘访问，不扩主体也不授历史恢复资格',()=>runsFixture(async({page,writes})=>{
 const scroll=page.getByLabel('横向查看检查点列表',{exact:true});await scroll.focus();assert.equal(await scroll.evaluate(el=>document.activeElement===el),true);await page.keyboard.press('ArrowRight');await page.waitForFunction(()=>document.querySelector('[aria-label="横向查看检查点列表"]')?.scrollLeft>0);assert.equal(await button(page,'从此检查点恢复').isDisabled(),true);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true);assert.match(await page.getByRole('region',{name:'Run检查点与状态路径',exact:true}).innerText(),/成本未知/);assert.deepEqual(writes,[]);await screenshot(page,'run-checkpoints-narrow');
}));
test('运行诊断撤权后清空旧状态图/事件与检查点，不继续展示旧Token或恢复入口',()=>runsFixture(async({page,writes,revoke})=>{
 revoke();await button(page,'重新完整读取').click();await page.getByRole('alert').filter({hasText:'Runtime HTTP 403'}).waitFor();assert.equal(await page.getByRole('region',{name:'运行详情',exact:true}).count(),0);assert.equal(await page.getByRole('img',{name:'七状态Run合法转移拓扑',exact:true}).count(),0);assert.equal(await button(page,'从此检查点恢复').count(),0);assert.deepEqual(writes,[]);
}));
