/** Actual SFC over controlled HTTP only. No model, database or real publication. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {join} from 'node:path';

test('Recovered original regression without bookmark supplies a hint only, preserving explicit release gates',{
 skip:process.env.WEEKLY_BUILDER_RELEASE_RECOVERED_REQUEST_HTTP!=='1',timeout:120000,
},async t=>{
 const {browser,profile}=await import('./support.mjs');const engine=await browser();let context;
 t.after(async()=>{try{await context?.close();}finally{await engine.close();}});
 context=await engine.newContext({viewport:{width:1280,height:1000}});await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',tenant:'default',role:'ADMIN'})));
 const page=await context.newPage();page.setDefaultTimeout(10000);
 const evidence=process.env.WEEKLY_BUILDER_RELEASE_RECOVERED_REQUEST_EVIDENCE;assert.ok(evidence);await mkdir(evidence,{recursive:true});
 const sample=JSON.parse(await readFile(new URL('./fixtures/rag-typed-record-native0-b.json',import.meta.url))),agent='rag-auth-http',sid='rag-auth-http-session',rid='11111111-2222-4333-8444-555555555555',ref='quality:'+rid;
 const principalToken='synthetic-identity-only-token',resourceToken='synthetic-resource-release-token';
 let row={agent_id:agent,version:'1',revision:1,status:'draft',system_prompt:'Synthetic credential HTTP test',model_alias:'default-chat',harness:'mock',config:{data_class:'public',tools:[],synthetic_rag:sample.mount},eval_run_ref:null,canary:{percent:0,allowlist:[]}};
 const session={id:sid,agent_id:agent,version:'1',revision:1,pending_action_id:null},binding={agent_id:agent,agent_version:'1',tenant_id:'default',owner:'human:alice'};
 const writes=[],unexpected=[];let principalReads=0,scenario='completed',reportReads=0;const negativeResults=[];
 await page.route('**/*',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;if(!/^\/(console|v1)\//u.test(path))return route.continue();
  if(request.method()!=='GET'){
   if(!((request.method()==='POST'&&path===`/console/agents/${agent}/versions/1/publish`)||(request.method()==='PUT'&&path===`/console/agents/${agent}/versions/1/canary`))){unexpected.push({method:request.method(),path});return route.abort();}
   const token=request.headers()['x-ai-user-token'],body=request.postDataJSON(),accepted=token===resourceToken;writes.push({method:request.method(),path,resource_header_present:!!token,resource_header_matches_explicit_input:accepted,status:accepted?200:401,percent:body.canary_percent??body.percent});
   if(!accepted)return route.fulfill({status:401,json:{detail:'user token required'}});
   assert.equal(body.expected_revision,row.revision);assert.deepEqual(body.canary_allowlist??body.allowlist,['human:alice']);
   row={...row,status:'published',revision:row.revision+1,canary:{percent:body.canary_percent??body.percent,allowlist:body.canary_allowlist??body.allowlist},eval_run_ref:body.eval_run_ref};return route.fulfill({json:row});
  }
  if(path==='/console/agents')return route.fulfill({json:[row]});
  if(path.endsWith('/eval-gate'))return route.fulfill({json:{mode:'formal',min_items:1,min_pass_rate:1,datasets:[]}});
  if(path.endsWith('/visibility'))return route.fulfill({json:{runtime_sync_enabled:true}});
  if(path==='/console/builder/evaluation-principal'){assert.equal(request.headers()['x-ai-user-token'],principalToken);principalReads++;return route.fulfill({json:{protocol:'builder-evaluation-principal-v1',agent_id:agent,version:'1',tenant_id:'default',user_id:'alice',subject:'human:alice',verified:true,source:'runtime-workbench-identity',selection_is_authorization:false}});}
  if(path.endsWith('/evaluation'))return route.fulfill({json:{status:'passed',reason:null,passed_items:1,total_items:1,pass_rate:1,source:'runtime-quality-v1',checked_at:'2026-11-10T00:00:00Z',eval_run_ref:ref,stored_eval_run_ref:row.eval_run_ref,policy:{mode:'formal',min_items:1,min_pass_rate:1,datasets:[]}}});
  if(path.endsWith('/quality/state')){
   assert.equal(request.headers()['x-ai-user-token'],principalToken);
   if(scenario==='denied')return route.fulfill({status:403,json:{detail:'Current assignment revoked'}});
   const hash='a'.repeat(64),dataset='22222222-2222-4222-8222-222222222222',requestId='33333333-3333-4333-8333-333333333333';
   const recovery={protocol:'builder-regression-recovery-v1',session_id:sid,tenant_id:'default',user_id:'alice',agent_id:agent,agent_version:'1',request_id:requestId,request_digest:hash,original_request:{request_id:requestId,dataset_id:dataset,expected_config_digest:hash,consent:true,agent_id:agent,agent_version:'1'},status:'verified_current_read',value:{regression_id:rid,status:'COMPLETED',revision:1,binding:{...binding,dataset_id:dataset,config_digest:hash},children:[],summary:{},created_at:'2026-11-10T00:00:00Z'},no_effect:false,can_start_new:true,authorizes_publication:false};
   if(scenario==='unknown')Object.assign(recovery,{status:'unknown',value:null,can_start_new:false});
   if(scenario==='wrong-target')recovery.value.binding.agent_id='other-agent';
   const bookmark=scenario==='conflicting-rid'?{status:'verified_current_read',reference_id:'44444444-4444-4444-8444-444444444444',value:{regression_id:'44444444-4444-4444-8444-444444444444',binding}}:{status:'no_bookmark',reference_id:null,value:null};
   return route.fulfill({json:{protocol:'builder-quality-state-v1',session_id:sid,tenant_id:'default',user_id:'alice',bookmark_is_receipt:false,authorizes_publication:false,references:{regression:bookmark},regression_request:recovery}});
  }
  if(path.endsWith('/report')){reportReads++;return route.fulfill({json:{report_id:ref,source:'runtime-quality-v1',regression_id:rid,binding,publish_eligible:true,status:'COMPLETED'}});}
  if(path.endsWith('/conversation'))return route.fulfill({json:{protocol:'builder-conversation-v1',session_id:sid,tenant_id:'default',user_id:'alice',turns:[],complete:true}});
  return route.fulfill({json:path.endsWith('/'+sid)?{session,baseline:row,actions:[]}:{sessions:[session]}});
 });
 const button=(name,scope=page)=>scope.getByRole('button',{name,exact:true});
 async function self(scope=page){await scope.getByLabel('本次本人核对用户令牌',{exact:true}).fill(principalToken);await button('只读核对当前本人评测主体',scope).click();await button('将已核本人加入本次评测白名单',scope).click();assert.equal(await scope.getByLabel('本次本人核对用户令牌',{exact:true}).inputValue(),'');}
 async function mutate(kind,scope,label){const reply=page.waitForResponse(r=>r.request().method()!=='GET'&&new URL(r.url()).pathname.endsWith('/'+kind));await button(kind==='publish'?'检查并发布':'检查并调整灰度',scope).click();await button('确认执行上述变更',scope).click();const response=await reply,raw=await response.text();await writeFile(join(evidence,label+'.txt'),raw,{flag:'wx'});return response.status();}
 await page.goto(profile.url+`/manage/releases?agent=${agent}&version=1`);await page.getByRole('heading',{name:agent+'@1 · draft',exact:true}).waitFor();await button('清空旧引用并准备0%候选').click();await self();
 assert.equal(await page.getByLabel('资源发布用户令牌',{exact:true}).inputValue(),'');assert.equal(await mutate('publish',page,'missing-resource-zero'),401);await page.getByText(/HTTP 401/u).waitFor();assert.equal(writes.length,1);assert.equal(row.status,'draft');
 await page.getByLabel('资源发布用户令牌',{exact:true}).fill(resourceToken);assert.equal(await mutate('publish',page,'explicit-resource-zero'),200);await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();assert.equal(row.canary.percent,0);
 await page.goto(profile.url+'/manage/builder-assistant?session='+sid);await page.getByLabel('当前搭建会话',{exact:true}).waitFor();await page.getByText('当前会话发布与灰度',{exact:true}).click();const release=page.getByLabel('当前会话发布与灰度',{exact:true});await release.getByRole('heading',{name:agent+'@1 · published',exact:true}).waitFor();
 for(const negative of ['unknown','wrong-target','conflicting-rid']){
  scenario=negative;const beforeReports=reportReads,beforeWrites=writes.length;
  await release.getByLabel('本次发布引用用户令牌',{exact:true}).fill(principalToken);await button('读取当前回归引用（未验证）',release).click();
  await button('读取当前回归引用（未验证）',release).isEnabled();
  if(negative==='unknown')await release.getByText('当前没有可读取的回归引用。可在下方按原规则准备0%候选，再完成实际回归；不会自动发布。',{exact:true}).waitFor();
  else await release.getByRole('alert').first().waitFor();
  assert.equal(await release.getByLabel('真实评测引用',{exact:true}).inputValue(),'');assert.equal(reportReads,beforeReports);assert.equal(writes.length,beforeWrites);
  negativeResults.push({scenario:negative,no_hint:true,no_report_read:true,no_write:true});
 }
 scenario='completed';
 await release.getByLabel('本次发布引用用户令牌',{exact:true}).fill(principalToken);await button('读取当前回归引用（未验证）',release).click();await release.getByText('已填入当前报告引用，仅是待核验提示；仍需在发布面板重新检查并人工确认。',{exact:true}).waitFor();assert.equal(await release.getByLabel('真实评测引用',{exact:true}).inputValue(),ref);assert.equal(writes.length,2);assert.equal(await release.getByLabel('资源发布用户令牌',{exact:true}).inputValue(),'');await button('只读重算评测结果',release).click();await release.getByRole('heading',{name:'当前策略重算 · passed',exact:true}).waitFor();
 await release.getByLabel('灰度比例',{exact:true}).fill('10');await self(release);assert.equal(await release.getByLabel('资源发布用户令牌',{exact:true}).inputValue(),'');assert.equal(await mutate('canary',release,'missing-resource-canary'),401);await release.getByText(/HTTP 401/u).waitFor();assert.equal(writes.length,3);assert.equal(row.canary.percent,0);
 await release.getByLabel('资源发布用户令牌',{exact:true}).fill(resourceToken);assert.equal(await mutate('canary',release,'explicit-resource-canary10'),200);await release.getByRole('status').filter({hasText:'操作成功'}).waitFor();assert.equal(row.canary.percent,10);
 await release.getByLabel('灰度比例',{exact:true}).fill('0');await self(release);await release.getByLabel('资源发布用户令牌',{exact:true}).fill(resourceToken);assert.equal(await mutate('canary',release,'explicit-resource-canary0'),200);await release.getByRole('status').filter({hasText:'操作成功'}).waitFor();assert.equal(row.canary.percent,0);
 assert.equal(writes.length,5);assert.deepEqual(writes.map(w=>w.status),[401,200,401,200,200]);assert.deepEqual(unexpected,[]);assert.equal(principalReads,3);
 for(const width of [1440,390]){await page.setViewportSize({width,height:1000});await page.screenshot({path:join(evidence,'recovered-release-'+width+'.png'),fullPage:true});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);}
 scenario='denied';const deniedReports=reportReads,deniedWrites=writes.length;await release.getByLabel('本次发布引用用户令牌',{exact:true}).fill(principalToken);await button('读取当前回归引用（未验证）',release).click();await page.getByText('发布权限已失效，请重新读取。',{exact:true}).waitFor();assert.equal(await page.getByLabel('真实评测引用',{exact:true}).count(),0);assert.equal(reportReads,deniedReports);assert.equal(writes.length,deniedWrites);negativeResults.push({scenario:'denied',cleared_parent_session:true,no_report_read:true,no_write:true});
 await writeFile(join(evidence,'recovered-request-ui-engineering.json'),JSON.stringify({scope:'Actual standalone+embedded SFC with controlled HTTP only; no real model/database/business publication',writes,negative_results:negativeResults,report_reads:reportReads,principal_reads:principalReads,identity_is_resource_authorization:false,unexpected_requests:unexpected,final_revision:row.revision,final_percent:row.canary.percent},null,2)+'\n',{flag:'wx'});
});
