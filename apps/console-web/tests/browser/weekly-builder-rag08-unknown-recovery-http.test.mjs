/** New quality-scope integration HTTP contracts only; no actual model/regression evidence. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
let browser,profile;
const enabled=process.env.WEEKLY_BUILDER_RAG08_UNKNOWN_RECOVERY_HTTP==='1';let engine;before(async()=>{if(enabled){({browser,profile}=await import('./support.mjs'));engine=await browser();}});after(async()=>engine?.close());
const sid='regression-http-session',agent='regression-http-agent',runId='run_'+'c'.repeat(20),hash='a'.repeat(64),did='11111111-1111-4111-8111-111111111111',rid='22222222-2222-4222-8222-222222222222',cid='33333333-3333-4333-8333-333333333333',captureReq='44444444-4444-4444-8444-444444444444',stamp='2026-11-07T13:00:00+00:00';
const op={user:'alice',tenant:'default',role:'ADMIN'},snapshot={agent_id:agent,version:'1',system_prompt:'公开人设',model_alias:'default-chat',harness:'mock',config:{tools:[],data_class:'public'}};
const session={id:sid,agent_id:agent,version:'1',revision:1,pending_action_id:null},url=()=>profile.url+'/manage/builder-assistant?session='+sid;
const attempt={protocol:'isolated-draft-debug-v1',attempt_id:did,debug_id:'debug_112233',source_agent:agent,source_version:'1',snapshot_digest:hash,fingerprint:'b'.repeat(64),status:'COMMITTED',revision:3,acknowledged:true,execution_mode:'local_real',formal_run:false,execution_started_at:stamp,result:{external_effect:false,execution_mode:'local_real',run_id:runId,run_state:'completed',snapshot_digest:hash}};
const capture={capture_id:cid,agent_id:agent,source_run_id:runId,input:'公开输入',expected_output:'公开答案',preview_digest:hash};
const dataset={dataset_id:did,agent_id:agent,owner:'human:alice',state:'frozen',revision:2,name:'合成回归集',capture_ids:[cid],dataset_digest:hash,created_at:stamp};
const binding={tenant_id:'default',owner:'human:alice',agent_id:agent,agent_version:'1',dataset_id:did,dataset_revision:2,dataset_digest:hash,config_digest:'b'.repeat(64)};
const regression=(status='COMPLETED')=>({regression_id:rid,status,revision:2,binding,children:[],summary:{},created_at:stamp});
const compatibility={schema:'quality-dataset-compatibility-v1',dataset_id:did,agent_id:agent,agent_version:'1',dataset_digest:hash,config_digest:'b'.repeat(64),snapshot_digest:'c'.repeat(64),policy_digest:'d'.repeat(64),status:'ready',compatible:true,case_count:1,compatible_cases:1,reason_codes:[],cases:[{case_id:cid,compatible:true,reason_codes:[]}],next_action:'run_regression'};
const report={report_id:'quality:'+rid,source:'runtime-quality-v1',regression_id:rid,status:'COMPLETED',selected_count:1,verified_count:1,passed_count:1,pass_rate:1,publish_eligible:true,reasons:[],binding,policy:{}};
let fixtureIndex=0;
async function fixture(action,handler,{existingRegression=null}={}){
 const fixtureId=++fixtureIndex,reads=[];
 const context=await engine.newContext({viewport:{width:1440,height:960}});await context.addInitScript(value=>localStorage.setItem('console.operator',JSON.stringify(value)),op);const page=await context.newPage();page.setDefaultTimeout(9000);page.on('dialog',dialog=>dialog.accept());const posts=[];
 const state=()=>({protocol:'builder-quality-state-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,bookmark_is_receipt:false,references:{capture:{status:'verified_current_read',reference_id:captureReq,value:capture},dataset:{status:'verified_current_read',reference_id:did,value:dataset},regression:existingRegression?{status:'verified_current_read',reference_id:rid,value:existingRegression}:{status:'no_bookmark',value:null}}});
 await page.route('**/console/builder/sessions**',async route=>{const request=route.request(),path=new URL(request.url()).pathname;reads.push({method:request.method(),path});
  if(path.includes('/quality/')){if(request.method()==='POST')posts.push({path,body:request.postData()?request.postDataJSON():null});return handler({route,request,path,state,setRegression:value=>existingRegression=value});}
  if(path.includes('/debug/'))return route.fulfill({json:path.endsWith('/source')?{protocol:'builder-debug-source-v1',agent_id:agent,version:'1',snapshot,snapshot_digest:hash,attempt_scope:'signed_human_and_target'}:{protocol:'builder-debug-active-v1',agent_id:agent,version:'1',active:null,previous_attempt:attempt,busy_other_target:false,attempt_scope:'signed_human_and_target'}});
  if(path.endsWith('/conversation'))return route.fulfill({json:{protocol:'builder-conversation-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,turns:[],complete:true}});
  return route.fulfill({json:path.endsWith('/'+sid)?{session,baseline:{...snapshot,revision:1,status:'draft'},actions:[]}:{sessions:[session]}});
 });
 try{await page.goto(url());await open(page);await action({page,posts});}catch(error){await mkdir(evidence,{recursive:true});const redact=text=>String(text).replace(/synthetic-(?:regression|debug|capture)-token/g,'[redacted-engineering-token]');await writeFile(join(evidence,'fixture-'+fixtureId+'-failure.json'),JSON.stringify({error:redact(error),alerts:(await page.getByRole('alert').allTextContents()).map(redact),requests:reads,posts:posts.map(x=>({path:x.path,request_id:x.body?.request_id}))},null,2)+'\n',{flag:'wx',mode:0o600});await page.screenshot({path:join(evidence,'fixture-'+fixtureId+'-failure.png'),fullPage:true,timeout:5000}).catch(()=>{});throw error;}finally{await context.close();}
}
async function token(page){await page.getByLabel('本次回归用户令牌',{exact:true}).fill('synthetic-regression-token');}
async function open(page){await page.getByLabel('本次会话调试用户令牌',{exact:true}).fill('synthetic-debug-token');await page.getByRole('button',{name:'核对会话草稿与本人调试账本',exact:true}).click();await page.getByLabel('本次固化用户令牌',{exact:true}).fill('synthetic-capture-token');await page.getByRole('button',{name:'核对本会话质量来源 Run',exact:true}).click();await page.getByRole('heading',{name:'冻结数据集并执行新的回归',exact:true}).waitFor();}
async function context(page){await token(page);await page.getByRole('button',{name:'读取本会话评测上下文',exact:true}).click();await page.getByText('已重新授权读取实际数据集与回归上下文；未创建或执行新任务。',{exact:true}).waitFor();}
async function start(page){await token(page);await page.getByRole('button',{name:'核对当前版本用例兼容性',exact:true}).click();await page.getByRole('heading',{name:'当前来源兼容',exact:true}).waitFor();await page.getByRole('checkbox',{name:'确认实际执行新的回归；不复用旧批准或旧报告',exact:true}).check();await token(page);await page.getByRole('button',{name:'执行本会话新的质量回归',exact:true}).click();}
function canonical(value){if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';if(value&&typeof value==='object')return '{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+canonical(value[k])).join(',')+'}';return JSON.stringify(value);}
function captureRecovery(){const wire={request_id:captureReq,run_id:runId,fields:['input','output'],expected_last_seq:12,preview_digest:hash,consent:true};const body={...wire,agent_id:agent,agent_version:'1'};return {protocol:'builder-capture-recovery-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,agent_id:agent,agent_version:'1',request_id:captureReq,request_digest:sha(canonical(body)),original_request:body,status:'verified_current_read',value:{...capture,request_binding:{protocol:'quality-capture-request-binding-v1',request_id:captureReq,request_digest:sha(canonical(wire)),tenant_id:op.tenant,subject:'human:alice',agent_id:agent,agent_version:'1',source_run_id:runId,source_last_seq:12,fields:['input','output']}},no_effect:false,can_start_new:true,authorizes_publication:false};}
async function defaults(args){const {route,path,state}=args;return route.fulfill({json:path.endsWith('/capture-recovery')?captureRecovery():path.endsWith('/state')?state():path.includes('/runs/')?{run_id:runId,agent_id:agent,agent_version:'1',state:'completed',last_seq:12}:path.endsWith('/compatibility')?compatibility:path.includes('/datasets/')?dataset:path.endsWith('/report')?report:regression()});}



const requestId='55555555-5555-4555-8555-555555555555';
const originalRequest={request_id:requestId,agent_id:agent,agent_version:'1',dataset_id:did,expected_config_digest:binding.config_digest,consent:true};
const recovery=(status='unknown',patch={})=>({protocol:'builder-regression-recovery-v1',session_id:sid,tenant_id:'default',user_id:'alice',agent_id:agent,agent_version:'1',status,request_id:requestId,request_digest:'e'.repeat(64),original_request:originalRequest,value:status==='verified_current_read'?regression():null,can_start_new:status==='verified_current_read',no_effect:false,authorizes_publication:false,...patch});
const stateWith=(state,ref)=>({...state(),regression_request:ref});
async function readServerContext(page){await token(page);await page.getByRole('button',{name:'读取本会话评测上下文',exact:true}).click();}

const evidence=process.env.WEEKLY_RAG08_UNKNOWN_RECOVERY_EVIDENCE;
const sha=x=>createHash('sha256').update(x).digest('hex');
async function rawIntent(request,name){assert.ok(evidence);await mkdir(evidence,{recursive:true});const bytes=request.postDataBuffer();assert.ok(Buffer.isBuffer(bytes));const raw=bytes.toString('utf8');assert.deepEqual(Buffer.from(raw,'utf8'),bytes);assert.equal(raw.includes('synthetic-regression-token'),false);const path=join(evidence,name+'-original-request.txt');await writeFile(path,bytes,{flag:'wx',mode:0o600});assert.deepEqual(await readFile(path),Buffer.from(raw,'utf8'));const body=JSON.parse(raw);return {body,raw_sha256:sha(raw),path};}
async function unknownCycle(name,bad=false){let original=null,recoveryGets=0;await fixture(async({page,posts})=>{
 await context(page);await start(page);await page.getByRole('alert').filter({hasText:'HTTP 502：评测来源或回执未通过当前授权与状态检查，请保留原请求标识。'}).waitFor();await page.waitForFunction(()=>{const input=[...document.querySelectorAll('label')].find(n=>n.textContent?.trim().startsWith('本次回归用户令牌'))?.querySelector('input');return input&&!input.disabled;},null,{timeout:9000});await page.getByLabel('会话评测未知恢复',{exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'执行本会话新的质量回归',exact:true}).isDisabled(),true);assert.equal(posts.length,1);assert.ok(original);assert.equal(posts[0].body.request_id,original.body.request_id);
 await token(page);await page.getByRole('button',{name:'只读核对本次评测原请求',exact:true}).click();
 if(bad){await page.getByText('回归与当前用户、目标版本或冻结数据集不一致。',{exact:true}).waitFor();assert.equal(await page.getByLabel('会话实际回归',{exact:true}).count(),0);assert.equal(await page.getByRole('button',{name:'读取本会话真实质量报告',exact:true}).count(),0);}else{await page.getByText('已读取原请求的实际回执，没有重发变更。',{exact:true}).waitFor();assert.ok((await page.getByLabel('会话实际回归',{exact:true}).innerText()).includes(rid));await token(page);await page.getByRole('button',{name:'读取本会话评测上下文',exact:true}).click();await page.getByText('已重新授权读取实际数据集与回归上下文；未创建或执行新任务。',{exact:true}).waitFor();}
 assert.equal(posts.length,1);assert.equal(recoveryGets,1);await writeFile(join(evidence,name+'-summary.json'),JSON.stringify({scope:'actual SFC controlled HTTP engineering, no real Run/model/DB',post_count:posts.length,recovery_get_count:recoveryGets,raw_utf8_sha256:original.raw_sha256,request_id:original.body.request_id,raw_bytes_available:true,wrong_binding_rejected:bad,no_resubmit:true})+'\n',{flag:'wx',mode:0o600});
 },async args=>{const {route,path,request,state,setRegression}=args;
 if(request.method()==='POST'){assert.ok(path.endsWith('/quality/regressions'));assert.equal(original,null);original=await rawIntent(request,name);return route.fulfill({status:502,json:{detail:'quality response unknown; read original request, never auto-resubmit'}});}
 assert.equal(request.method(),'GET');
 if(path.includes('/regressions/by-request/')){assert.ok(original);assert.equal(path.split('/').at(-1),original.body.request_id);recoveryGets++;const result=bad?{...regression(),binding:{...binding,config_digest:'f'.repeat(64)}}:regression();if(!bad)setRegression(result);return route.fulfill({json:result});}
 if(path.endsWith('/state')&&original){const body={...original.body,agent_id:agent,agent_version:'1'};const ref=recovery('verified_current_read',{request_id:body.request_id,original_request:body,value:regression()});return route.fulfill({json:stateWith(state,ref)});}
 return defaults(args);
 });}
test('RAG08 actual SFC: original POST exact UTF8 archived then 502 unknown -> GET original request -> same regression, never POST twice',{skip:!enabled},()=>unknownCycle('valid'));
test('RAG08 actual SFC: original recovery wrong current config stays blocked, no second POST/report',{skip:!enabled},()=>unknownCycle('wrong-config',true));
