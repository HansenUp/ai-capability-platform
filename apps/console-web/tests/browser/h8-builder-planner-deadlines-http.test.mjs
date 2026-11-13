/** Real browser timers/fetch cancellation with delayed HTTP doubles, no inference. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const op={user:'alice',tenant:'default',role:'ADMIN'},sid='e'.repeat(64),agent='agent-'+sid.slice(0,32);
const session={id:sid,agent_id:agent,version:'1',revision:1,pending_action_id:null},stamp='2026-11-08T00:00:00+00:00';
const question='迟到但有效的原规划澄清回执。';

async function fixture(kind,timeoutExpected,action){
 const context=await engine.newContext();await context.addInitScript(value=>localStorage.setItem('console.operator',JSON.stringify(value)),op);
 const page=await context.newPage();page.setDefaultTimeout(8000);page.on('dialog',dialog=>dialog.accept());
 assert.equal(typeof page.clock?.install,'function','browser clock unavailable; do not substitute a constant mirror test');
 await page.clock.install();
 let release,received,input,persisted=false;const gate=new Promise(resolve=>release=resolve),started=new Promise(resolve=>received=resolve);
 const posts=[],recoveries=[],otherWrites=[];
 const turn=()=>({id:'clock-turn',request_id:kind==='start'?'start-'+input.request_id:input.request_id,state:'completed',
  input:kind==='start'?{request_id:'start-'+input.request_id,message:input.message,expected_revision:0}:input,
  result:{decision:'clarify',draft:null,question},created_at:stamp});
 const history=()=>({protocol:'builder-conversation-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,turns:persisted?[turn()]:[],complete:true});
 const startResult=()=>({protocol:'builder-conversation-start-v1',request_id:input.request_id,session_id:sid,tenant_id:op.tenant,user_id:op.user,
  agent_id:agent,version:'1',state:'completed',session,turn:turn(),replayed:false});
 await page.route('**/console/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  const plan=kind==='start'?path==='/console/builder/conversation-starts':path===`/console/builder/sessions/${sid}/conversation`;
  if(plan&&request.method()==='POST'){
   input=request.postDataJSON();posts.push(input);received();await gate;persisted=true;
   try{return await route.fulfill({json:kind==='start'?startResult():{turn:turn(),replayed:false}});}catch(error){if(!timeoutExpected)throw error;return;}
  }
  if(kind==='start'&&path.startsWith('/console/builder/conversation-starts/')){
   assert.equal(request.method(),'GET');assert.equal(path.split('/').at(-1),input.request_id);recoveries.push(path);
   return route.fulfill({json:{...startResult(),replayed:true}});
  }
  if(request.method()!=='GET'){otherWrites.push(path);return route.fulfill({status:599,json:{detail:'unexpected business write'}});}
  if(path.endsWith('/conversation')){if(input)recoveries.push(path);return route.fulfill({json:history()});}
  if(path==='/console/agents')return route.fulfill({json:[]});
  return route.fulfill({json:path.endsWith('/'+sid)?{session,baseline:null,actions:[]}:{sessions:kind==='start'?[]:[session]}});
 });
 const credential=()=>page.getByLabel(kind==='start'?'本次直接搭建用户令牌':'本次规划用户令牌',{exact:true});
 try{
  await page.goto(profile.url+'/manage/builder-assistant'+(kind==='start'?'':'?session='+sid));
  await page.getByLabel(kind==='start'?'想创建什么 Agent':'本轮自然语言需求',{exact:true}).fill('为公开展览创建问答助手，只进行规划。');
  await credential().fill('synthetic-clock-human');
  await page.getByRole('button',{name:kind==='start'?'描述需求并开始搭建':'发送需求并规划',exact:true}).click();await started;
  await action({page,posts,recoveries,otherWrites,credential,release,started,input:()=>input,persist:()=>persisted=true});
 }catch(error){if(process.env.H8_BUILDER_EVIDENCE){await mkdir(process.env.H8_BUILDER_EVIDENCE,{recursive:true});const base=join(process.env.H8_BUILDER_EVIDENCE,'planner-clock-'+kind+'-failure-'+Date.now());await page.screenshot({path:base+'.png',fullPage:true});await writeFile(base+'.json',JSON.stringify({error:String(error),posts,recoveries,otherWrites,url:page.url()},null,2)+'\n');}throw error;}
 finally{release();await context.close();}
}

for(const kind of ['conversation','start']){
 test(`浏览器虚拟时钟：${kind}超过旧130秒预算的真实延迟回执仍可采用`,()=>fixture(kind,false,async({page,posts,recoveries,otherWrites,credential,release})=>{
  await page.clock.fastForward(131000);
  assert.equal(await credential().isDisabled(),true,'request must remain active beyond old timeout');
  assert.equal(posts.length,1);assert.equal(await page.getByText(question,{exact:true}).count(),0);
  release();await page.getByText(question,{exact:true}).waitFor();
  assert.equal(posts.length,1);assert.deepEqual(otherWrites,[]);
  assert.equal(await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]).includes('synthetic-clock-human')),false);
 }));
 test(`浏览器虚拟时钟：${kind}超过360秒转原ID只读恢复，不自动重派`,()=>fixture(kind,true,async({page,posts,recoveries,otherWrites,credential,release,input,persist})=>{
  const original=input().request_id;
  const aborted=page.waitForEvent('requestfailed',request=>request.method()==='POST'&&request.postDataJSON()?.request_id===original);
  await page.clock.fastForward(361000);await aborted;
  if(kind==='start'){await credential().waitFor({state:'visible'});assert.equal(await credential().isDisabled(),false);}
  else {await page.getByLabel('规划结果恢复',{exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'只读核对本轮规划',exact:true}).isDisabled(),false);}
  assert.equal(posts.length,1);release();persist();
  assert.equal(await page.getByText(question,{exact:true}).count(),0,'late aborted reply cannot become adopted success');
  if(kind==='start'){
   await page.getByRole('heading',{name:'搭建启动结果待核对',exact:true}).waitFor();
   const records=await page.evaluate(()=>Object.entries(sessionStorage).filter(([key])=>key.startsWith('builder.start.recovery:')).map(([,value])=>JSON.parse(value)));
   assert.deepEqual(records,[{request_id:original}]);
   await credential().fill('synthetic-clock-human');await page.getByRole('button',{name:'只读恢复本次搭建启动',exact:true}).click();
  }else{
   await page.getByLabel('规划结果恢复',{exact:true}).waitFor();
   await page.getByRole('button',{name:'只读核对本轮规划',exact:true}).click();
  }
  await page.getByText(question,{exact:true}).waitFor();assert.equal(posts.length,1);assert.ok(recoveries.length>=1);assert.deepEqual(otherWrites,[]);
 }));
}
