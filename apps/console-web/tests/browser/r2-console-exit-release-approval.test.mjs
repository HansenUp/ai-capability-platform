/** HTTP page contracts for bounded R2 release/approval exits; no backend/business completion claims. */
import {before,after,test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {browser,profile,apply,mockLedgerRead} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const button=(p,name)=>p.getByRole('button',{name,exact:true});
const reference='quality:11111111-1111-1111-1111-111111111111';
const row={agent_id:'exit-release',version:'1',revision:2,status:'published',system_prompt:'已发布合成人设',model_alias:'mock',harness:'mock',config:{tools:[]},eval_run_ref:reference,canary:{percent:20,allowlist:[]}};
const draft={...row,version:'2',status:'draft',system_prompt:'修改后的合成人设',canary:{percent:0,allowlist:['human:alice']}};
const gate={mode:'formal',min_items:1,min_pass_rate:1,datasets:[]};
const evaluation={status:'blocked',reason:'synthetic evidence not passed',passed_items:0,total_items:1,pass_rate:0,source:'runtime-quality-v1',checked_at:'2026-11-07T00:00:00Z',eval_run_ref:reference,stored_eval_run_ref:reference,policy:gate,sample_details:[{sample_label:'sample-1',verdict:'not_passed',reasons:['score_not_passed']}]};
async function capture(p,name){if(!process.env.R2_CONSOLE_EXIT_SHOTS)return;await mkdir(process.env.R2_CONSOLE_EXIT_SHOTS,{recursive:true});await p.screenshot({path:join(process.env.R2_CONSOLE_EXIT_SHOTS,name+'.png'),fullPage:false});}
async function releaseFixture(action){const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));const page=await context.newPage();page.setDefaultTimeout(7000);let denied=false;const writes=[];
 await page.route('**/console/**',route=>{const req=route.request(),path=new URL(req.url()).pathname;if(req.method()!=='GET'){writes.push(path);return route.fulfill({status:409,json:{detail:'not expected'}});}if(denied)return route.fulfill({status:403,json:{detail:'private-server-text'}});if(path==='/console/agents')return route.fulfill({json:[row,draft]});if(path.endsWith('/eval-gate'))return route.fulfill({json:gate});if(path.endsWith('/evaluation'))return route.fulfill({json:evaluation});if(path.endsWith('/visibility'))return route.fulfill({json:{runtime_sync_enabled:true}});return route.fulfill({status:404,json:{detail:'missing'}});});
 try{await page.goto(profile.url+'/manage/releases?agent=exit-release&version=1');await page.getByRole('heading',{name:/exit-release@1/}).waitFor();await action({page,writes,deny:()=>denied=true});}finally{await context.close();}}
test('发布版本/diff/评测对照/样本表在宽窄屏均为键盘可达局部横滚区域',()=>releaseFixture(async({page,writes})=>{
 await page.getByLabel('目标版本',{exact:true}).selectOption('2');await button(page,'只读重算评测结果').click();await page.getByRole('heading',{name:'当前策略重算 · blocked',exact:true}).waitFor();await button(page,'保留当前结果作只读对照').click();
 for(const width of [1440,390]){await page.setViewportSize({width,height:1000});for(const name of ['发布版本表，可横向滚动','版本差异表，可横向滚动','评测对照表，可横向滚动','评测样本表，可横向滚动']){const area=page.getByRole('region',{name,exact:true});await area.focus();assert.equal(await area.evaluate(el=>document.activeElement===el),true);assert.ok(await area.evaluate(el=>el.clientWidth<=innerWidth));}assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await capture(page,'release-exit-'+width);}
 assert.equal(writes.length,0);
}));
test('回滚确认获得键盘焦点，Escape回触发按钮且不写入',()=>releaseFixture(async({page,writes})=>{
 const trigger=button(page,'检查回滚');await trigger.click();const confirmation=page.getByRole('alertdialog',{name:'确认发布变更',exact:true});await confirmation.waitFor();assert.equal(await confirmation.evaluate(el=>document.activeElement===el),true);await confirmation.press('Escape');assert.equal(await confirmation.count(),0);assert.equal(await trigger.evaluate(el=>document.activeElement===el),true);assert.equal(writes.length,0);
}));
test('未通过证据保留补证出口，不能确认发布或放量',()=>releaseFixture(async({page,writes})=>{
 await button(page,'只读重算评测结果').click();await page.getByRole('heading',{name:'发布前需要处理',exact:true}).waitFor();await page.getByLabel('灰度比例',{exact:true}).fill('50');assert.equal(await button(page,'检查并调整灰度').isDisabled(),true);assert.equal(await button(page,'确认执行上述变更').count(),0);assert.equal(writes.length,0);
}));
test('发布列表刷新撤权清除旧快照，不冒充无记录成功态',()=>releaseFixture(async({page,writes,deny})=>{
 deny();await button(page,'刷新版本').click();await page.getByText('版本未能读取，未保留旧版本或评测结果。请核对权限与服务状态后只读刷新。',{exact:true}).waitFor();assert.equal(await page.getByRole('heading',{name:/exit-release@1/}).count(),0);assert.equal(await page.getByRole('cell',{name:'exit-release',exact:true}).count(),0);assert.equal(await page.getByText('private-server-text',{exact:true}).count(),0);assert.equal(writes.length,0);
}));
test('审批队列与历史保留只读/撤权边界，宽窄屏不溢出且不产生审批写',async()=>{
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(7000);let denied=false;const writes=[];
 await page.route('**/v1/**',async route=>{const req=route.request(),path=new URL(req.url()).pathname;if(req.method()!=='GET')writes.push(path);if(await mockLedgerRead(route))return;if(path==='/v1/approvals')return route.fulfill({json:{items:[],next_cursor:null}});if(path==='/v1/approvals/history')return route.fulfill({status:denied?403:200,json:denied?{detail:'private-approval-text'}:{items:[{run_id:'approval-private-history',call_id:'history-call',outcome:'approved',at:'2026-11-07T00:00:00Z'}],next_cursor:null}});return route.fulfill({status:404,json:{detail:'missing'}});});
 try{await page.goto(profile.url+'/manage/approvals');await apply(page,'synthetic-owner-token');await button(page,'读取待审批队列').click();await page.getByText('当前读取范围无待审批记录。',{exact:true}).waitFor();await button(page,'读取审批历史').click();await page.getByRole('cell',{name:'approval-private-history',exact:true}).waitFor();for(const width of [1440,390]){await page.setViewportSize({width,height:1000});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await capture(page,'approval-exit-'+width);}denied=true;await button(page,'读取审批历史').click();await page.getByRole('status').filter({hasText:'HTTP 403'}).waitFor();assert.equal(await page.getByRole('cell',{name:'approval-private-history',exact:true}).count(),0);assert.equal(await page.getByText('当前读取范围无审批历史记录。',{exact:true}).count(),0);assert.equal(writes.length,0);}finally{await context.close();}
});
