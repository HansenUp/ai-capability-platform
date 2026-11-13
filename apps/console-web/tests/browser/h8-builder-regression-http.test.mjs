/** HTTP contracts only: unknown recovery and false quality grants, not actual model/regression evidence. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const sid='regression-http-session',agent='regression-http-agent',runId='run_'+'c'.repeat(20),hash='a'.repeat(64),did='11111111-1111-4111-8111-111111111111',rid='22222222-2222-4222-8222-222222222222',cid='33333333-3333-4333-8333-333333333333',captureReq='44444444-4444-4444-8444-444444444444',stamp='2026-11-07T13:00:00+00:00';
const op={user:'alice',tenant:'default',role:'ADMIN'},snapshot={agent_id:agent,version:'1',system_prompt:'公开人设',model_alias:'default-chat',harness:'mock',config:{tools:[],data_class:'public'}};
const session={id:sid,agent_id:agent,version:'1',revision:1,pending_action_id:null},url=profile.url+'/manage/builder-assistant?session='+sid;
const attempt={protocol:'isolated-draft-debug-v1',attempt_id:did,debug_id:'debug_112233',source_agent:agent,source_version:'1',snapshot_digest:hash,fingerprint:'b'.repeat(64),status:'COMMITTED',revision:3,acknowledged:true,execution_mode:'local_real',formal_run:false,execution_started_at:stamp,result:{external_effect:false,execution_mode:'local_real',run_id:runId,run_state:'completed',snapshot_digest:hash}};
const capture={capture_id:cid,agent_id:agent,source_run_id:runId,input:'公开输入',expected_output:'公开答案',preview_digest:hash};
const dataset={dataset_id:did,agent_id:agent,owner:'human:alice',state:'frozen',revision:2,name:'合成回归集',capture_ids:[cid],dataset_digest:hash,created_at:stamp};
const binding={tenant_id:'default',owner:'human:alice',agent_id:agent,agent_version:'1',dataset_id:did,dataset_revision:2,dataset_digest:hash,config_digest:'b'.repeat(64)};
const regression=(status='COMPLETED')=>({regression_id:rid,status,revision:2,binding,children:[],summary:{},created_at:stamp});
const compatibility={schema:'quality-dataset-compatibility-v1',dataset_id:did,agent_id:agent,agent_version:'1',dataset_digest:hash,config_digest:'b'.repeat(64),snapshot_digest:'c'.repeat(64),policy_digest:'d'.repeat(64),status:'ready',compatible:true,case_count:1,compatible_cases:1,reason_codes:[],cases:[{case_id:cid,compatible:true,reason_codes:[]}],next_action:'run_regression'};
const report={report_id:'quality:'+rid,source:'runtime-quality-v1',regression_id:rid,status:'COMPLETED',selected_count:1,verified_count:1,passed_count:1,pass_rate:1,publish_eligible:true,reasons:[],binding,policy:{}};
async function fixture(action,handler,{existingRegression=null}={}){
 const context=await engine.newContext({viewport:{width:1440,height:960}});await context.addInitScript(value=>localStorage.setItem('console.operator',JSON.stringify(value)),op);const page=await context.newPage();page.setDefaultTimeout(9000);page.on('dialog',dialog=>dialog.accept());const posts=[];
 const state=()=>({protocol:'builder-quality-state-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,bookmark_is_receipt:false,references:{capture:{status:'verified_current_read',reference_id:captureReq,value:capture},dataset:{status:'verified_current_read',reference_id:did,value:dataset},regression:existingRegression?{status:'verified_current_read',reference_id:rid,value:existingRegression}:{status:'no_bookmark',value:null}}});
 await page.route('**/console/builder/sessions**',async route=>{const request=route.request(),path=new URL(request.url()).pathname;
  if(path.includes('/quality/')){if(request.method()==='POST')posts.push({path,body:request.postData()?request.postDataJSON():null});return handler({route,request,path,state,setRegression:value=>existingRegression=value});}
  if(path.includes('/debug/'))return route.fulfill({json:path.endsWith('/source')?{protocol:'builder-debug-source-v1',agent_id:agent,version:'1',snapshot,snapshot_digest:hash,attempt_scope:'signed_human_and_target'}:{protocol:'builder-debug-active-v1',agent_id:agent,version:'1',active:null,previous_attempt:attempt,busy_other_target:false,attempt_scope:'signed_human_and_target'}});
  if(path.endsWith('/conversation'))return route.fulfill({json:{protocol:'builder-conversation-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,turns:[],complete:true}});
  return route.fulfill({json:path.endsWith('/'+sid)?{session,baseline:{...snapshot,revision:1,status:'draft'},actions:[]}:{sessions:[session]}});
 });
 try{await page.goto(url);await open(page);await action({page,posts});}finally{await context.close();}
}
async function token(page){await page.getByLabel('本次回归用户令牌',{exact:true}).fill('synthetic-regression-token');}
async function open(page){await page.getByLabel('本次会话调试用户令牌',{exact:true}).fill('synthetic-debug-token');await page.getByRole('button',{name:'核对会话草稿与本人调试账本',exact:true}).click();await page.getByLabel('本次固化用户令牌',{exact:true}).fill('synthetic-capture-token');await page.getByRole('button',{name:'核对本会话质量来源 Run',exact:true}).click();await page.getByRole('heading',{name:'冻结数据集并执行新的回归',exact:true}).waitFor();}
async function context(page){await token(page);await page.getByRole('button',{name:'读取本会话评测上下文',exact:true}).click();await page.getByText('已重新授权读取实际数据集与回归上下文；未创建或执行新任务。',{exact:true}).waitFor();}
async function start(page){await token(page);await page.getByRole('button',{name:'核对当前版本用例兼容性',exact:true}).click();await page.getByRole('heading',{name:'当前来源兼容',exact:true}).waitFor();await page.getByRole('checkbox',{name:'确认实际执行新的回归；不复用旧批准或旧报告',exact:true}).check();await token(page);await page.getByRole('button',{name:'执行本会话新的质量回归',exact:true}).click();}
async function defaults(args){const {route,path,state}=args;return route.fulfill({json:path.endsWith('/state')?state():path.includes('/runs/')?{run_id:runId,agent_id:agent,agent_version:'1',state:'completed',last_seq:12}:path.endsWith('/compatibility')?compatibility:path.includes('/datasets/')?dataset:path.endsWith('/report')?report:regression()});}

test('HTTP合同：启动回归丢响应刷新后只读原request，不生成新UUID或重复POST',()=>{
 let requestId;
 return fixture(async({page,posts})=>{await context(page);await start(page);await page.getByRole('heading',{name:'评测变更结果待核对',exact:true}).waitFor();assert.equal(posts.length,1);assert.deepEqual(Object.keys(posts[0].body).sort(),['consent','dataset_id','expected_config_digest','request_id']);assert.equal(posts[0].body.expected_config_digest,'b'.repeat(64));await page.reload();await open(page);await page.getByRole('heading',{name:'评测变更结果待核对',exact:true}).waitFor();await token(page);await page.getByRole('button',{name:'只读核对本次评测原请求',exact:true}).click();await page.getByRole('heading',{name:'实际回归：COMPLETED',exact:true}).waitFor();assert.equal(posts.length,1);assert.equal(await page.evaluate(()=>Object.keys(sessionStorage).filter(k=>k.startsWith('builder.regression.recovery:')).length),0);
 },async args=>{if(args.request.method()==='POST'&&args.path.endsWith('/regressions')){requestId=args.request.postDataJSON().request_id;args.setRegression(regression());return args.route.abort('failed');}if(args.path.includes('/regressions/by-request/'))assert.ok(args.path.endsWith(requestId));return defaults(args);});
});

test('HTTP合同：伪造通过报告的错配置绑定不能显示发布入口',()=>fixture(async({page,posts})=>{
 await context(page);await token(page);await page.getByRole('button',{name:'读取本会话真实质量报告',exact:true}).click();await page.getByText('质量报告与当前选定的 Agent、版本、配置或冻结数据集不匹配，请重新加载正确范围。',{exact:true}).waitFor();assert.equal(await page.getByRole('link',{name:'前往当前版本确认发布',exact:true}).count(),0);assert.equal(await page.getByLabel('会话实际质量报告',{exact:true}).count(),0);assert.equal(posts.length,0);
},async args=>args.path.endsWith('/report')?args.route.fulfill({json:{...report,binding:{...binding,config_digest:'e'.repeat(64)}}}):defaults(args),{existingRegression:regression()}));

test('HTTP合同：未知取消只读到CANCEL_REQUESTED仍不授报告或新回归',()=>{
 let cancelled=false;
 return fixture(async({page,posts})=>{await context(page);await token(page);await page.getByRole('button',{name:'请求取消本次实际回归',exact:true}).click();await page.getByRole('heading',{name:'评测变更结果待核对',exact:true}).waitFor();assert.equal(posts.length,1);await token(page);await page.getByRole('button',{name:'只读核对本次评测原请求',exact:true}).click();await page.getByRole('heading',{name:'实际回归：CANCEL_REQUESTED',exact:true}).waitFor();assert.equal(posts.length,1);assert.equal(await page.getByRole('button',{name:'读取本会话真实质量报告',exact:true}).count(),0);assert.equal(await page.getByRole('button',{name:'使用当前用例创建新数据集',exact:true}).isDisabled(),true);
 },async args=>{if(args.request.method()==='POST'){cancelled=true;args.setRegression(regression('CANCEL_REQUESTED'));return args.route.abort('failed');}if(args.path.endsWith('/regressions/'+rid))return args.route.fulfill({json:regression(cancelled?'CANCEL_REQUESTED':'EXECUTING')});return defaults(args);},{existingRegression:regression('EXECUTING')});
});
