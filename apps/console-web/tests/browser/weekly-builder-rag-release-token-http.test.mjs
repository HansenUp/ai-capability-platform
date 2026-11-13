/** Actual SFC over controlled HTTP only. No model, database or real publication. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {join} from 'node:path';

test('RAG publication requires separate explicit resource credential on standalone zero and embedded canary actions',{
 skip:process.env.WEEKLY_BUILDER_RAG_RELEASE_TOKEN_HTTP!=='1',timeout:120000,
},async t=>{
 const {browser,profile}=await import('./support.mjs');const engine=await browser();let context;
 t.after(async()=>{try{await context?.close();}finally{await engine.close();}});
 context=await engine.newContext({viewport:{width:1280,height:1000}});await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',tenant:'default',role:'ADMIN'})));
 const page=await context.newPage();page.setDefaultTimeout(10000);
 const evidence=process.env.WEEKLY_BUILDER_RAG_RELEASE_TOKEN_EVIDENCE;assert.ok(evidence);await mkdir(evidence,{recursive:true});
 const sample=JSON.parse(await readFile(new URL('./fixtures/rag-typed-record-native0-b.json',import.meta.url))),agent='rag-auth-http',sid='rag-auth-http-session',rid='11111111-2222-4333-8444-555555555555',ref='quality:'+rid;
 const principalToken='synthetic-identity-only-token',resourceToken='synthetic-resource-release-token';
 let row={agent_id:agent,version:'1',revision:1,status:'draft',system_prompt:'Synthetic credential HTTP test',model_alias:'default-chat',harness:'mock',config:{data_class:'public',tools:[],synthetic_rag:sample.mount},eval_run_ref:null,canary:{percent:0,allowlist:[]}};
 const session={id:sid,agent_id:agent,version:'1',revision:1,pending_action_id:null},binding={agent_id:agent,agent_version:'1',tenant_id:'default',owner:'human:alice'};
 const writes=[],unexpected=[];let principalReads=0;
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
  if(path.endsWith('/quality/state')){assert.equal(request.headers()['x-ai-user-token'],principalToken);return route.fulfill({json:{protocol:'builder-quality-state-v1',session_id:sid,tenant_id:'default',user_id:'alice',bookmark_is_receipt:false,authorizes_publication:false,references:{regression:{status:'verified_current_read',reference_id:rid,value:{regression_id:rid,binding}}}}});}
  if(path.endsWith('/report'))return route.fulfill({json:{report_id:ref,source:'runtime-quality-v1',regression_id:rid,binding,publish_eligible:true,status:'COMPLETED'}});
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
 await release.getByLabel('本次发布引用用户令牌',{exact:true}).fill(principalToken);await button('读取当前回归引用（未验证）',release).click();await release.getByText('已填入当前报告引用，仅是待核验提示；仍需在发布面板重新检查并人工确认。',{exact:true}).waitFor();await button('只读重算评测结果',release).click();await release.getByRole('heading',{name:'当前策略重算 · passed',exact:true}).waitFor();
 await release.getByLabel('灰度比例',{exact:true}).fill('10');await self(release);assert.equal(await release.getByLabel('资源发布用户令牌',{exact:true}).inputValue(),'');assert.equal(await mutate('canary',release,'missing-resource-canary'),401);await release.getByText(/HTTP 401/u).waitFor();assert.equal(writes.length,3);assert.equal(row.canary.percent,0);
 await release.getByLabel('资源发布用户令牌',{exact:true}).fill(resourceToken);assert.equal(await mutate('canary',release,'explicit-resource-canary10'),200);await release.getByRole('status').filter({hasText:'操作成功'}).waitFor();assert.equal(row.canary.percent,10);
 await release.getByLabel('灰度比例',{exact:true}).fill('0');await self(release);await release.getByLabel('资源发布用户令牌',{exact:true}).fill(resourceToken);assert.equal(await mutate('canary',release,'explicit-resource-canary0'),200);await release.getByRole('status').filter({hasText:'操作成功'}).waitFor();assert.equal(row.canary.percent,0);
 assert.equal(writes.length,5);assert.deepEqual(writes.map(w=>w.status),[401,200,401,200,200]);assert.deepEqual(unexpected,[]);assert.equal(principalReads,3);
 await writeFile(join(evidence,'resource-token-ui-engineering.json'),JSON.stringify({scope:'Actual standalone+embedded SFC with controlled HTTP only; no real model/database/business publication',writes,principal_reads:principalReads,identity_is_resource_authorization:false,unexpected_requests:unexpected,final_revision:row.revision,final_percent:row.canary.percent},null,2)+'\n',{flag:'wx'});
});
