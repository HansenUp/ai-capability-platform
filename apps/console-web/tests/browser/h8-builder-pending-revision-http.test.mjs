/** UI HTTP contracts only; no assertion of model competence. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const op={user:'alice',tenant:'default',role:'ADMIN'},sid='pending-revision-http',oldId='1'.repeat(32),oldDigest='a'.repeat(64),newId='2'.repeat(32),newDigest='b'.repeat(64);
const action=(id,digest,persona)=>({id,request_id:id,state:'pending',payload_digest:digest,payload:{message:'公开需求',call:{expected_revision:0,arguments:{system_prompt:persona,model_alias:'default-chat',harness:'mock',config:{tools:[],x_keep:{count:3}}}}},diff:[],result:null,expires_at:'2099-01-01T00:00:00Z'});
async function fixture(run,decision='propose',lost=false){
 const context=await engine.newContext({viewport:{width:390,height:844}});await context.addInitScript(value=>localStorage.setItem('console.operator',JSON.stringify(value)),op);const page=await context.newPage();page.setDefaultTimeout(8000);let actions=[action(oldId,oldDigest,'旧人设')],turns=[],posts=0,writes=0,cancels=0;
 const session=()=>({id:sid,agent_id:'pending-revision-agent',version:'1',revision:1,pending_action_id:actions.find(a=>a.state==='pending')?.id??null});
 await page.route('**/console/builder/sessions**',async route=>{
  const req=route.request(),path=new URL(req.url()).pathname;
  if(path.endsWith('/conversation')&&req.method()==='GET')return route.fulfill({json:{protocol:'builder-conversation-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,complete:true,turns}});
  if(path.endsWith('/conversation')&&req.method()==='POST'){
   posts++;const input=req.postDataJSON();assert.equal(input.expected_revision,0);assert.equal(input.revise_proposal_id,oldId);assert.equal(input.revise_proposal_digest,oldDigest);assert.equal(req.headers()['x-ai-user-token'],'synthetic-token');
   const row={id:'turn-revision',request_id:input.request_id,input:{...input,proposal_basis:{protocol:'builder-pending-revision-basis-v1',action_id:oldId,action_digest:oldDigest,claimed_session_revision:1}},state:lost?'planning':'completed',result:lost?null:decision==='propose'?{decision,proposal_action_id:newId}:{decision,question:'还需补充什么？'},created_at:'2026-11-08T00:00:00Z'};turns=[row];
   if(lost)return route.abort('failed');if(decision==='propose'){actions[0].state='cancelled';actions.push(action(newId,newDigest,'新指定人设'));}return route.fulfill({json:{turn:row,replayed:false}});
  }
  if(path.endsWith('/cancel')&&path.includes('/conversation/')){cancels++;turns[0].state='cancelled';turns[0].result=null;return route.fulfill({json:{state:'cancelled',inference_physically_stopped:false}});}
  if(req.method()!=='GET'){writes++;return route.fulfill({status:500,json:{detail:'unexpected write'}});}
  return route.fulfill({json:path.endsWith('/'+sid)?{session:session(),baseline:null,actions}:{sessions:[session()]}});
 });
 try{await page.goto(profile.url+'/manage/builder-assistant?session='+sid);await page.getByRole('heading',{name:'待确认差异',exact:true}).waitFor();await run({page,counts:()=>({posts,writes,cancels}),actions:()=>actions});}finally{await context.close();}
}
const checkbox=page=>page.getByRole('checkbox',{name:'以当前待确认提案继续修改（尚未保存）',exact:true});
async function select(page){await page.getByText('查看完整待确认配置',{exact:true}).click();await checkbox(page).check();await page.getByLabel('本轮自然语言需求',{exact:true}).fill('仅将人设改为新指定人设，完整保留配置。');await page.getByLabel('本次规划用户令牌',{exact:true}).fill('synthetic-token');}
test('完整快照后显式选择修订，发送原提案绑定，替换后重新核对且无保存',()=>fixture(async({page,counts,actions})=>{
 assert.equal(await checkbox(page).isDisabled(),true);await select(page);assert.equal(await page.getByRole('button',{name:'确认保存草稿',exact:true}).isDisabled(),true);await page.getByRole('button',{name:'发送需求并规划',exact:true}).click();await page.getByText('新指定人设',{exact:false}).first().waitFor();assert.equal(actions()[0].state,'cancelled');assert.deepEqual(counts(),{posts:1,writes:0,cancels:0});assert.equal(await checkbox(page).isChecked(),false);assert.equal(await checkbox(page).isDisabled(),true);assert.equal(await page.getByLabel('本次规划用户令牌',{exact:true}).inputValue(),'');assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
}));
test('澄清保留旧提案，用户可退出修订继续原人工核对',()=>fixture(async({page,counts,actions})=>{
 await select(page);await page.getByRole('button',{name:'发送需求并规划',exact:true}).click();await page.getByText('还需补充什么？',{exact:true}).waitFor();assert.equal(actions()[0].state,'pending');await checkbox(page).uncheck();assert.equal(await page.getByRole('button',{name:'确认保存草稿',exact:true}).isDisabled(),false);assert.deepEqual(counts(),{posts:1,writes:0,cancels:0});
},'clarify'));
test('修订丢响应锁旧确认，只读恢复后显式取消原turn，不重投、不取消原提案',()=>fixture(async({page,counts,actions})=>{
 await select(page);await page.getByRole('button',{name:'发送需求并规划',exact:true}).click();await page.getByLabel('规划结果恢复',{exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'确认保存草稿',exact:true}).isDisabled(),true);await page.getByRole('button',{name:'只读核对本轮规划',exact:true}).click();await page.getByRole('button',{name:'停止本轮规划',exact:true}).click();await page.getByText('已停止本轮继续产生提案；不代表模型推理已物理停止，不会重新派发。',{exact:true}).waitFor();assert.equal(await checkbox(page).isChecked(),false);assert.equal(actions()[0].state,'pending');assert.deepEqual(counts(),{posts:1,writes:0,cancels:1});assert.equal(await page.getByRole('button',{name:'确认保存草稿',exact:true}).isDisabled(),false);
},'propose',true));
