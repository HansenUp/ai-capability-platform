import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const version=()=>({agent_id:'quality-ui',version:'1',status:'draft',system_prompt:'prompt',model_alias:'default-chat',harness:'mock',config:{},eval_run_ref:null,canary:{percent:100,allowlist:[]}});
const gate={mode:'flag',min_items:1,min_pass_rate:1,datasets:[]};
test('发布响应丢失后锁住重投，只读核对不发送第二次写入',async()=>{
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6000);let row=version(),writes=0;
 await page.route('**/console/**',async route=>{const req=route.request(),path=new URL(req.url()).pathname;if(path==='/console/agents'&&req.method()==='GET')return route.fulfill({json:[row]});if(path.endsWith('/eval-gate'))return route.fulfill({json:gate});if(path.endsWith('/publish')){writes++;row={...row,status:'published'};return route.abort('failed');}return route.fulfill({status:404,json:{detail:'missing'}});});
 try{
  await page.goto(profile.url+'/manage/releases?agent=quality-ui&version=1');await page.getByLabel('显式确认开发态评测通过（非真实评测验收）').check();await page.getByRole('button',{name:'检查并发布',exact:true}).click();await page.getByRole('button',{name:'确认执行上述变更',exact:true}).click();
  await page.getByRole('heading',{name:'变更结果尚未确认'}).waitFor();assert.equal(writes,1);assert.equal(await page.getByRole('button',{name:'确认执行上述变更',exact:true}).count(),0);assert.equal(await page.getByRole('button',{name:'检查并发布',exact:true}).isDisabled(),true);
  await page.getByRole('button',{name:'只读核对此次变更',exact:true}).click();await page.getByRole('button',{name:'已核对当前状态，结束本次操作',exact:true}).waitFor();assert.equal(writes,1);
  await page.getByRole('button',{name:'已核对当前状态，结束本次操作',exact:true}).click();assert.equal(writes,1);assert.equal(await page.getByRole('heading',{name:'变更结果尚未确认'}).count(),0);
 }finally{await context.close();}
});
test('旧身份结构检查迟到响应不会写入新身份页面',async()=>{
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6000);let release,seen;const requested=new Promise(r=>seen=r),delayed=new Promise(r=>release=r);
 await page.route('**/console/**',async route=>{const req=route.request(),path=new URL(req.url()).pathname;if(path==='/console/agents')return route.fulfill({json:[version()]});if(path.endsWith('/eval-gate'))return route.fulfill({json:gate});if(path.endsWith('/visibility'))return route.fulfill({json:{runtime_sync_enabled:true}});if(path.endsWith('/debug-readiness')){seen();await delayed;return route.fulfill({json:{agent_id:'quality-ui',version:'1',configuration_valid:false,config_digest:'a'.repeat(64),validation_scope:'local_structural_subset',runtime_validation:'not_checked',issues:[{code:'OLD',severity:'error',message:'旧身份结构错误不应展示'}]}});}return route.fulfill({status:404});});
 try{
  await page.goto(profile.url+'/manage/releases?agent=quality-ui&version=1');await page.getByRole('button',{name:'读取配置结构检查',exact:true}).click();await requested;await page.getByText(/工作身份与开发环境设置/).click();await page.getByLabel('用户',{exact:true}).fill('bob');await page.getByRole('button',{name:'应用开发身份',exact:true}).click();release();await page.getByRole('button',{name:'评测与发布',exact:true}).waitFor();await page.getByRole('button',{name:'评测与发布',exact:true}).click();assert.equal(await page.getByText('旧身份结构错误不应展示',{exact:true}).count(),0);await page.getByRole('region',{name:'发布机器检查项',exact:true}).locator('[data-check=configuration]').getByText('尚未读取',{exact:true}).waitFor();
 }finally{release();await context.close();}
});
test('草稿保存响应丢失后只读核对找不到版本也不会解锁重投',async()=>{
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6000);let writes=0;
 await page.route('**/console/**',async route=>{const req=route.request(),path=new URL(req.url()).pathname;if(path==='/console/agents'){if(req.method()==='GET')return route.fulfill({json:[]});writes++;return route.abort('failed');}return route.fulfill({status:404});});
 try{
  await page.goto(profile.url+'/manage/advanced-agent');await page.getByLabel('Agent ID',{exact:true}).fill('unknown-draft');await page.getByRole('button',{name:'仅保存草稿',exact:true}).click();await page.getByRole('heading',{name:'变更结果尚未确认'}).waitFor();await page.getByRole('button',{name:'只读核对此次变更',exact:true}).click();await page.getByRole('status').filter({hasText:'继续保持写入锁'}).waitFor();assert.equal(await page.getByRole('button',{name:'仅保存草稿',exact:true}).isDisabled(),true);assert.equal(writes,1);
 }finally{await context.close();}
});
