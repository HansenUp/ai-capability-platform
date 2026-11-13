/** An authorization response is not proof that startup allocation never happened. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const op={user:'alice',tenant:'default',role:'ADMIN'},sid='9'.repeat(64),agent='agent-'+sid.slice(0,32);
const stamp='2026-11-08T00:00:00+00:00',session={id:sid,agent_id:agent,version:'1',revision:1,pending_action_id:null};
for(const status of [401,403])test(`HTTP：启动已登记但POST收到${status}仍保留原nonce，只读恢复不新派发`,async()=>{
 const context=await engine.newContext();await context.addInitScript(value=>localStorage.setItem('console.operator',JSON.stringify(value)),op);
 const page=await context.newPage();page.setDefaultTimeout(8000);page.on('dialog',dialog=>dialog.accept());let original;
 const posts=[],reads=[],otherWrites=[];
 const turn=()=>({id:'persisted-start-turn',request_id:'start-'+original.request_id,state:'completed',
  input:{request_id:'start-'+original.request_id,message:original.message,expected_revision:0},
  result:{decision:'clarify',draft:null,question:'请补充要回答的公开问题类别。'},created_at:stamp});
 await page.route('**/console/**',route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path==='/console/builder/conversation-starts'&&request.method()==='POST'){
   original=request.postDataJSON();posts.push(original);
   // The allocation and initial intent exist even though this response denies
   // current authorization. Only the original readback can resolve its result.
   return route.fulfill({status,json:{detail:'authorization lost after persistent allocation'}});
  }
  if(path.startsWith('/console/builder/conversation-starts/')){
   assert.equal(request.method(),'GET');assert.equal(path.split('/').at(-1),original.request_id);reads.push(path);
   return route.fulfill({json:{protocol:'builder-conversation-start-v1',request_id:original.request_id,
    session_id:sid,tenant_id:op.tenant,user_id:op.user,agent_id:agent,version:'1',state:'completed',session,turn:turn(),replayed:true}});
  }
  if(request.method()!=='GET'){otherWrites.push(path);return route.fulfill({status:599,json:{detail:'unexpected business mutation'}});}
  if(path.endsWith('/conversation'))return route.fulfill({json:{protocol:'builder-conversation-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,turns:[turn()],complete:true}});
  if(path==='/console/agents')return route.fulfill({json:[]});
  return route.fulfill({json:path.endsWith('/'+sid)?{session,baseline:null,actions:[]}:{sessions:[]}});
 });
 try{
  await page.goto(profile.url+'/manage/builder-assistant');
  await page.getByLabel('想创建什么 Agent',{exact:true}).fill('PRIVATE_ALREADY_REGISTERED_INTENT');
  await page.getByLabel('本次直接搭建用户令牌',{exact:true}).fill('synthetic-one-use-token');
  await page.getByRole('button',{name:'描述需求并开始搭建',exact:true}).click();
  await page.getByRole('heading',{name:'搭建启动结果待核对',exact:true}).waitFor();
  assert.equal(posts.length,1);assert.equal(await page.getByRole('button',{name:'描述需求并开始搭建',exact:true}).isDisabled(),true);
  const saved=await page.evaluate(()=>Object.entries(sessionStorage).filter(([key])=>key.startsWith('builder.start.recovery:')).map(([,value])=>JSON.parse(value)));
  assert.deepEqual(saved,[{request_id:original.request_id}]);
  assert.equal(await page.getByLabel('本次直接搭建用户令牌',{exact:true}).inputValue(),'');
  assert.ok(!await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]).includes('synthetic-one-use-token')));
  await page.reload();await page.getByRole('heading',{name:'搭建启动结果待核对',exact:true}).waitFor();
  await page.getByLabel('本次直接搭建用户令牌',{exact:true}).fill('synthetic-renewed-token');
  await page.getByRole('button',{name:'只读恢复本次搭建启动',exact:true}).click();
  await page.waitForURL(url=>url.searchParams.get('session')===sid);
  await page.getByText('请补充要回答的公开问题类别。',{exact:true}).waitFor();
  assert.equal(posts.length,1);assert.equal(reads.length,1);assert.deepEqual(otherWrites,[]);
 }finally{await context.close();}
});
