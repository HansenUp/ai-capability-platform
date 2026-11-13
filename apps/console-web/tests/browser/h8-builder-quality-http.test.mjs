/** HTTP adapter/UI contracts; no model or real quality source is proven here. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const sid='quality-http-session',agent='quality-http-agent',runId='run_'+'c'.repeat(20),digest='a'.repeat(64),uuid='11111111-1111-4111-8111-111111111111';
const op={user:'alice',tenant:'default',role:'ADMIN'},snapshot={agent_id:agent,version:'1',system_prompt:'公开人设',model_alias:'default-chat',harness:'mock',config:{tools:[],data_class:'public'}};
const session={id:sid,agent_id:agent,version:'1',revision:1,pending_action_id:null},url=profile.url+'/manage/builder-assistant?session='+sid;
const row={protocol:'isolated-draft-debug-v1',attempt_id:uuid,debug_id:'debug_112233',source_agent:agent,source_version:'1',snapshot_digest:digest,fingerprint:'b'.repeat(64),status:'COMMITTED',revision:3,acknowledged:true,execution_mode:'local_real',formal_run:false,execution_started_at:'2026-11-07T13:00:00+00:00',result:{external_effect:false,execution_mode:'local_real',run_id:runId,run_state:'completed',snapshot_digest:digest}};
const source={run_id:runId,agent_id:agent,agent_version:'1',state:'completed',last_seq:12};
const preview={run_id:runId,preview_digest:digest,source_digest:'b'.repeat(64),source_last_seq:12,redaction_policy_version:'synthetic-redact-v1',fields:['input','output'],input:'公开合成输入',expected_output:'公开合成答案',warnings:[]};
const receipt={capture_id:uuid,agent_id:agent,source_run_id:runId,input:'公开合成输入',expected_output:'公开合成答案',preview_digest:digest};
async function fixture(action,qualityHandler){
 const context=await engine.newContext({viewport:{width:1440,height:960}});await context.addInitScript(value=>localStorage.setItem('console.operator',JSON.stringify(value)),op);const page=await context.newPage();page.setDefaultTimeout(8000);page.on('dialog',dialog=>dialog.accept());const capturePosts=[];
 await page.route('**/console/builder/sessions**',async route=>{const request=route.request(),path=new URL(request.url()).pathname;
  if(path.includes('/quality/')){if(path.endsWith('/captures')&&request.method()==='POST')capturePosts.push(request.postDataJSON());return qualityHandler({route,request,path,capturePosts});}
  if(path.includes('/debug/'))return route.fulfill({json:path.endsWith('/source')?{protocol:'builder-debug-source-v1',agent_id:agent,version:'1',snapshot,snapshot_digest:digest,attempt_scope:'signed_human_and_target'}:{protocol:'builder-debug-active-v1',agent_id:agent,version:'1',active:null,previous_attempt:row,busy_other_target:false,attempt_scope:'signed_human_and_target'}});
  if(path.endsWith('/conversation'))return route.fulfill({json:{protocol:'builder-conversation-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,turns:[],complete:true}});
  return route.fulfill({json:path.endsWith('/'+sid)?{session,baseline:{...snapshot,revision:1,status:'draft'},actions:[]}:{sessions:[session]}});
 });
 try{await page.goto(url);await open(page);await action({page,capturePosts});}finally{await context.close();}
}
async function open(page){await page.getByLabel('本次会话调试用户令牌',{exact:true}).fill('synthetic-debug-token');await page.getByRole('button',{name:'核对会话草稿与本人调试账本',exact:true}).click();await page.getByRole('heading',{name:'从这个实际 Run 固化用例',exact:true}).waitFor();}
async function token(page){await page.getByLabel('本次固化用户令牌',{exact:true}).fill('synthetic-capture-token');}
async function makePreview(page){await token(page);await page.getByRole('button',{name:'核对本会话质量来源 Run',exact:true}).click();await page.getByText('已核对当前会话的已完成实际 Run，尚未读取到此 Run 的已固化回执。',{exact:true}).waitFor();await token(page);await page.getByRole('button',{name:'生成本会话脱敏预览',exact:true}).click();}
async function consent(page){await page.getByRole('checkbox',{name:'我已核对本会话脱敏内容，并明确授权固化此用例',exact:true}).check();await token(page);await page.getByRole('button',{name:'确认固化当前会话用例',exact:true}).click();}
async function defaults({route,path}){return route.fulfill({json:path.endsWith('/state')?{protocol:'builder-quality-state-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,bookmark_is_receipt:false,references:{capture:{status:'no_bookmark',value:null},dataset:{status:'no_bookmark',value:null},regression:{status:'no_bookmark',value:null}}}:path.endsWith('/preview')?preview:path.endsWith('/captures')?receipt:source});}

test('HTTP合同：只在真实预览和明确consent后固化，令牌不进入确认body或存储',()=>fixture(async({page,capturePosts})=>{
 await makePreview(page);await page.getByLabel('会话脱敏预览',{exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'确认固化当前会话用例',exact:true}).isDisabled(),true);assert.equal(capturePosts.length,0);await consent(page);await page.getByLabel('会话实际固化回执',{exact:true}).waitFor();assert.equal(capturePosts.length,1);assert.equal(capturePosts[0].consent,true);assert.equal(capturePosts[0].preview_digest,digest);assert.ok(!JSON.stringify(capturePosts).includes('synthetic-capture-token'));assert.equal(await page.getByLabel('本次固化用户令牌',{exact:true}).inputValue(),'');assert.ok(!await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]).includes('synthetic-capture-token')));
},defaults));

test('HTTP合同：固化丢响应刷新只恢复最小请求标识，GET原回执且不重投',()=>{
 let requestId;
 return fixture(async({page,capturePosts})=>{
  await makePreview(page);await page.getByLabel('会话脱敏预览',{exact:true}).waitFor();await consent(page);await page.getByRole('heading',{name:'固化结果待核对',exact:true}).waitFor();assert.equal(capturePosts.length,1);const recovery=await page.evaluate(()=>Object.entries(sessionStorage).filter(([k])=>k.startsWith('builder.capture.recovery:')).map(([,v])=>JSON.parse(v)));assert.deepEqual(Object.keys(recovery[0]).sort(),['preview_digest','request_id','run_id']);assert.equal(recovery[0].request_id,requestId);await page.reload();await open(page);await page.getByRole('heading',{name:'固化结果待核对',exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'确认固化当前会话用例',exact:true}).count(),0);await token(page);await page.getByRole('button',{name:'只读核对本次固化回执',exact:true}).click();await page.getByLabel('会话实际固化回执',{exact:true}).waitFor();assert.equal(capturePosts.length,1);assert.equal(await page.evaluate(()=>Object.keys(sessionStorage).filter(k=>k.startsWith('builder.capture.recovery:')).length),0);
 },async args=>{if(args.path.endsWith('/captures')&&args.request.method()==='POST'){requestId=args.request.postDataJSON().request_id;return args.route.abort('failed');}if(args.path.includes('/by-request/')){assert.ok(args.path.endsWith(requestId));return args.route.fulfill({json:receipt});}return defaults(args);});
});

test('HTTP合同：错事件序号预览不能进入consent或固化',()=>fixture(async({page,capturePosts})=>{
 await makePreview(page);await page.getByText('脱敏预览与本次来源或字段选择不一致。',{exact:true}).waitFor();assert.equal(await page.getByLabel('会话脱敏预览',{exact:true}).count(),0);assert.equal(capturePosts.length,0);
},async args=>args.path.endsWith('/preview')?args.route.fulfill({json:{...preview,source_last_seq:13}}):defaults(args)));
