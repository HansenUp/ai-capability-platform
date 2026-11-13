/** Embedded publication HTTP contracts; not actual publication evidence. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const op={user:'alice',tenant:'default',role:'ADMIN'},sid='release-http',agent='release-target',rid='11111111-2222-3333-4444-555555555555';
const session={id:sid,agent_id:agent,version:'1',revision:1,pending_action_id:null};
const binding={agent_id:agent,agent_version:'1',tenant_id:op.tenant,owner:'human:alice'};
const row={agent_id:agent,version:'1',revision:1,status:'draft',system_prompt:'public',model_alias:'default-chat',harness:'mock',config:{tools:[]},eval_run_ref:null,canary:{percent:0,allowlist:[]}};
async function fixture(action,foreign=false,abortMutations=false){
 const context=await engine.newContext({viewport:{width:1440,height:960}});await context.addInitScript(op=>localStorage.setItem('console.operator',JSON.stringify(op)),op);const page=await context.newPage();page.setDefaultTimeout(8000);const writes=[];let agentReads=0;
 await page.route('**/console/**',async route=>{const request=route.request(),path=new URL(request.url()).pathname;
  if(request.method()!=='GET'){writes.push(path);if(abortMutations)return route.abort('failed');return route.fulfill({status:409,json:{detail:'unexpected write'}});}
  if(path.endsWith('/quality/state')){assert.equal(request.headers()['x-ai-user-token'],'release-token');return route.fulfill({json:{protocol:'builder-quality-state-v1',session_id:sid,tenant_id:'default',user_id:'alice',bookmark_is_receipt:false,authorizes_publication:false,references:{regression:{status:'verified_current_read',reference_id:rid,value:{regression_id:rid,binding:foreign?{...binding,agent_id:'foreign'}:binding}}}}});}
  if(path.endsWith('/report'))return route.fulfill({json:{report_id:'quality:'+rid,source:'runtime-quality-v1',regression_id:rid,binding,publish_eligible:true,status:'COMPLETED'}});
  if(path.endsWith('/conversation'))return route.fulfill({json:{protocol:'builder-conversation-v1',session_id:sid,tenant_id:'default',user_id:'alice',turns:[],complete:true}});
  if(path==='/console/agents'){agentReads++;return route.fulfill({json:[row,{...row,agent_id:'other-target'}]});}
  if(path.endsWith('/eval-gate'))return route.fulfill({json:{mode:'formal',min_items:1,min_pass_rate:1,datasets:[]}});
  if(path.endsWith('/visibility'))return route.fulfill({json:{runtime_sync_enabled:true}});
  if(path.endsWith('/evaluation'))return route.fulfill({json:{status:'blocked',reason:'not passed',passed_items:0,total_items:1,pass_rate:0,source:'runtime-quality-v1',checked_at:'2026-11-07T00:00:00Z',eval_run_ref:'quality:'+rid,stored_eval_run_ref:null,policy:{mode:'formal',min_items:1,min_pass_rate:1,datasets:[]}}});
  return route.fulfill({json:path.endsWith('/'+sid)?{session,baseline:row,actions:[]}:{sessions:[session]}});
 });
 try{await page.goto(profile.url+'/manage/builder-assistant?session='+sid);await page.getByLabel('当前搭建会话',{exact:true}).waitFor();await action(page,writes,()=>agentReads);}finally{await context.close();}
}
test('HTTP合同：同会话发布懒挂载、固定target且不显示身份或跨目标导航',()=>fixture(async(page,writes,reads)=>{
 assert.equal(reads(),0);await page.getByText('当前会话发布与灰度',{exact:true}).click();
 const panel=page.getByLabel('当前会话发布与灰度',{exact:true});await panel.getByRole('heading',{name:agent+'@1 · draft',exact:true}).waitFor();
 assert.equal(await panel.getByRole('button',{name:'应用开发身份',exact:true}).count(),0);
 assert.equal(await panel.getByRole('link',{name:'批量发布、下线与管理变更',exact:true}).count(),0);
 assert.equal(await panel.getByRole('cell',{name:'other-target',exact:true}).count(),0);assert.equal(writes.length,0);
}));
test('HTTP合同：当前报告只填hint，SharedView仍重验并阻断不通过放量',()=>fixture(async(page,writes)=>{
 await page.getByText('当前会话发布与灰度',{exact:true}).click();const panel=page.getByLabel('当前会话发布与灰度',{exact:true});
 await panel.getByRole('heading',{name:agent+'@1 · draft',exact:true}).waitFor();await page.getByLabel('本次发布引用用户令牌',{exact:true}).fill('release-token');await page.getByRole('button',{name:'读取当前回归引用（未验证）',exact:true}).click();
 await page.getByText('已填入当前报告引用，仅是待核验提示；仍需在发布面板重新检查并人工确认。',{exact:true}).waitFor();assert.equal(await panel.getByLabel('真实评测引用',{exact:true}).inputValue(),'quality:'+rid);assert.equal(await page.getByLabel('本次发布引用用户令牌',{exact:true}).inputValue(),'');
 await panel.getByRole('button',{name:'只读重算评测结果',exact:true}).click();await panel.getByRole('heading',{name:'发布前需要处理',exact:true}).waitFor();await panel.getByLabel('灰度比例',{exact:true}).fill('100');assert.equal(await panel.getByRole('button',{name:'检查并发布',exact:true}).isDisabled(),true);assert.equal(writes.length,0);
}));
test('HTTP合同：其他target的质量书签不能填当前发布引用',()=>fixture(async(page,writes)=>{
 await page.getByText('当前会话发布与灰度',{exact:true}).click();const panel=page.getByLabel('当前会话发布与灰度',{exact:true});await panel.getByRole('heading',{name:agent+'@1 · draft',exact:true}).waitFor();
 await page.getByLabel('本次发布引用用户令牌',{exact:true}).fill('release-token');await page.getByRole('button',{name:'读取当前回归引用（未验证）',exact:true}).click();await page.getByText('质量引用不属于当前会话目标或用户。',{exact:true}).waitFor();assert.equal(await panel.getByLabel('真实评测引用',{exact:true}).inputValue(),'');assert.equal(writes.length,0);
},true));
test('HTTP合同：读取quality提示不覆盖已编辑灰度比例与白名单',()=>fixture(async(page,writes)=>{
 await page.getByText('当前会话发布与灰度',{exact:true}).click();const panel=page.getByLabel('当前会话发布与灰度',{exact:true});await panel.getByRole('heading',{name:agent+'@1 · draft',exact:true}).waitFor();
 await panel.getByLabel('灰度比例',{exact:true}).fill('37');await panel.getByLabel('灰度白名单（每行或逗号分隔）',{exact:true}).fill('human:alice');
 await page.getByLabel('本次发布引用用户令牌',{exact:true}).fill('release-token');await page.getByRole('button',{name:'读取当前回归引用（未验证）',exact:true}).click();await page.getByText('已填入当前报告引用，仅是待核验提示；仍需在发布面板重新检查并人工确认。',{exact:true}).waitFor();
 assert.equal(await panel.getByLabel('真实评测引用',{exact:true}).inputValue(),'quality:'+rid);assert.equal(await panel.getByLabel('灰度比例',{exact:true}).inputValue(),'37');assert.equal(await panel.getByLabel('灰度白名单（每行或逗号分隔）',{exact:true}).inputValue(),'human:alice');assert.equal(writes.length,0);
}));
test('HTTP合同：发布结果未知时折叠不卸载回执或解除全局变更锁',()=>fixture(async(page,writes)=>{
 await page.getByText('当前会话发布与灰度',{exact:true}).click();const panel=page.getByLabel('当前会话发布与灰度',{exact:true});await panel.getByRole('heading',{name:agent+'@1 · draft',exact:true}).waitFor();
 await panel.getByRole('button',{name:'清空旧引用并准备0%候选',exact:true}).click();await panel.getByLabel('灰度白名单（每行或逗号分隔）',{exact:true}).fill('human:alice');await panel.getByRole('button',{name:'检查并发布',exact:true}).click();await panel.getByRole('button',{name:'确认执行上述变更',exact:true}).click();
 await panel.getByRole('heading',{name:'变更结果尚未确认',exact:true}).waitFor();assert.equal(writes.length,1);
 await page.getByText('当前会话发布与灰度',{exact:true}).click();assert.equal(await page.getByLabel('系统提示词',{exact:true}).isDisabled(),true);await page.getByText('当前会话发布与灰度',{exact:true}).click();await panel.getByRole('heading',{name:'变更结果尚未确认',exact:true}).waitFor();assert.equal(writes.length,1);
},false,true));
