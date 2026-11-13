/** HTTP contracts only; actual draft runner coverage is in h8-builder-debug-live. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const sid='debug-http-session',agent='debug-http-agent',digest='a'.repeat(64),stamp='2026-11-07T13:00:00+00:00';
const op={user:'alice',tenant:'default',role:'ADMIN'},snapshot={agent_id:agent,version:'1',system_prompt:'公开人设',model_alias:'default-chat',harness:'mock',config:{tools:[],data_class:'public'}};
const session={id:sid,agent_id:agent,version:'1',revision:1,pending_action_id:null};
const source={protocol:'builder-debug-source-v1',agent_id:agent,version:'1',snapshot,snapshot_digest:digest,attempt_scope:'signed_human_and_target'};
const active=row=>({protocol:'builder-debug-active-v1',agent_id:agent,version:'1',active:row,busy_other_target:false,attempt_scope:'signed_human_and_target'});
function attempt(id,state='PREPARED'){return {protocol:'isolated-draft-debug-v1',attempt_id:id,debug_id:'debug_112233',source_agent:agent,source_version:'1',snapshot_digest:digest,fingerprint:'b'.repeat(64),status:state,revision:state==='PREPARED'?1:2,acknowledged:false,execution_mode:'local_real',formal_run:false,execution_started_at:state==='PREPARED'?null:stamp,result:state==='PREPARED'?null:{external_effect:false,execution_mode:'local_real',run_id:'run_'+'c'.repeat(20),run_state:'completed',snapshot_digest:digest}};}
async function fixture(action,handler){
 const context=await engine.newContext({viewport:{width:1440,height:960}});await context.addInitScript(value=>localStorage.setItem('console.operator',JSON.stringify(value)),op);const page=await context.newPage();page.setDefaultTimeout(8000);page.on('dialog',dialog=>dialog.accept());const posts=[];
 await page.route('**/console/builder/sessions**',async route=>{const request=route.request(),path=new URL(request.url()).pathname;
  if(path.includes('/debug/')){if(request.method()==='POST')posts.push({path,body:request.postDataJSON()});return handler({route,request,path});}
  if(path.endsWith('/conversation'))return route.fulfill({json:{protocol:'builder-conversation-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,turns:[],complete:true}});
  return route.fulfill({json:path.endsWith('/'+sid)?{session,baseline:{...snapshot,revision:1,status:'draft'},actions:[]}:{sessions:[session]}});
 });
 try{await page.goto(profile.url+'/manage/builder-assistant?session='+sid);await page.getByRole('heading',{name:'调试这个草稿',exact:true}).waitFor();await action({page,posts});}finally{await context.close();}
}
async function token(page){await page.getByLabel('本次会话调试用户令牌',{exact:true}).fill('synthetic-debug-token');}
async function read(page){await token(page);await page.getByRole('button',{name:'核对会话草稿与本人调试账本',exact:true}).click();}
async function confirm(page){await page.getByRole('button',{name:'确认本次会话调试操作',exact:true}).click();await page.getByRole('alertdialog',{name:'会话草稿调试操作确认',exact:true}).waitFor({state:'hidden'});}

test('HTTP合同：登记确认可Escape退出并返回按钮；UUID在确认后才提交',()=>fixture(async({page,posts})=>{
 await read(page);await page.getByText('已核对当前已保存草稿与本人账本，尚未登记或执行。',{exact:true}).waitFor();await page.getByRole('checkbox',{name:'确认使用公开合成输入并按当前草稿真实隔离执行',exact:true}).check();await token(page);await page.getByRole('button',{name:'登记本次会话草稿调试',exact:true}).click();const dialog=page.getByRole('alertdialog',{name:'会话草稿调试操作确认',exact:true});await dialog.waitFor();assert.equal(await dialog.evaluate(e=>e===document.activeElement),true);assert.equal(posts.length,0);await page.keyboard.press('Escape');await dialog.waitFor({state:'hidden'});assert.equal(await page.getByRole('button',{name:'登记本次会话草稿调试',exact:true}).evaluate(e=>e===document.activeElement),true);assert.equal(posts.length,0);await token(page);await page.getByRole('button',{name:'登记本次会话草稿调试',exact:true}).click();await confirm(page);assert.equal(posts.length,1);assert.match(posts[0].body.attempt_id,/^[a-f0-9-]{36}$/);assert.equal(posts[0].body.expected_digest,digest);assert.ok(!JSON.stringify(posts[0].body).includes('synthetic-debug-token'));assert.equal(await page.getByLabel('本次会话调试用户令牌',{exact:true}).inputValue(),'');
},async({route,request,path})=>{if(path.endsWith('/source'))return route.fulfill({json:source});if(request.method()==='GET')return route.fulfill({json:active(null)});assert.equal(request.headers()['x-ai-user-token'],'synthetic-debug-token');return route.fulfill({json:attempt(request.postDataJSON().attempt_id)});}));

test('HTTP合同：执行丢响应只读精确恢复原UUID，不重新登记或执行',()=>{
 const id='11111111-1111-4111-8111-111111111111';let committed=false;
 return fixture(async({page,posts})=>{
  await read(page);await page.getByRole('heading',{name:'已登记，尚未执行',exact:true}).waitFor();await token(page);await page.getByRole('button',{name:'执行此已登记调试一次',exact:true}).click();await confirm(page);await page.getByRole('heading',{name:'调试结果待核对',exact:true}).waitFor();assert.equal(posts.length,1);assert.ok(posts[0].path.endsWith('/execute'));await token(page);await page.getByRole('button',{name:'只读恢复本次原调试登记',exact:true}).click();await page.getByRole('heading',{name:'已取得执行回执',exact:true}).waitFor();assert.equal(posts.length,1);assert.equal(await page.getByRole('heading',{name:'调试结果待核对',exact:true}).count(),0);assert.equal(await page.getByRole('button',{name:'执行此已登记调试一次',exact:true}).count(),0);
 },async({route,request,path})=>{if(request.method()==='POST'){committed=true;return route.abort('failed');}if(path.endsWith('/source'))return route.fulfill({json:source});return route.fulfill({json:path.endsWith('/attempts')?active(attempt(id)):attempt(id,committed?'COMMITTED':'PREPARED')});});
});

test('HTTP合同：错目标账本拒绝投影，不能登记或执行',()=>fixture(async({page,posts})=>{
 await read(page);await page.getByText('调试回执与当前会话草稿不匹配，未采用返回内容。',{exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'登记本次会话草稿调试',exact:true}).isDisabled(),true);assert.equal(posts.length,0);assert.equal(await page.getByText('PRIVATE_OTHER_TARGET',{exact:true}).count(),0);
},async({route})=>route.fulfill({json:{...active(null),agent_id:'PRIVATE_OTHER_TARGET'}})));
