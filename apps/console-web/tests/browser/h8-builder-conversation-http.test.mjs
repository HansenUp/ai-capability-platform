/** HTTP contracts only. These tests do not prove local-model planning quality. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const op={user:'alice',tenant:'default',role:'ADMIN'},sid='conversation-http-session',url=profile.url+'/manage/builder-assistant?session='+sid;
const stamp='2026-11-07T13:00:00+00:00';
const session={id:sid,agent_id:'conversation-http-agent',version:'1',revision:1,pending_action_id:null};
function turn(input,state='completed',result={decision:'clarify',question:'这个Agent主要面向哪类用户？'}){return {id:'conversation-turn-1',request_id:input.request_id,state,input,result,created_at:stamp};}
async function fixture(action,handler){
 const context=await engine.newContext({viewport:{width:1440,height:960}});await context.addInitScript(value=>localStorage.setItem('console.operator',JSON.stringify(value)),op);const page=await context.newPage();page.setDefaultTimeout(8000);page.on('dialog',dialog=>dialog.accept());let turns=[],posts=0,otherWrites=0;
 const history=()=>({protocol:'builder-conversation-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,turns,complete:true});
 await page.route('**/console/builder/sessions**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path.endsWith('/conversation')||path.endsWith('/cancel')){
   if(request.method()==='POST')posts++;
   return handler({route,request,path,history,setTurns:value=>turns=value,posts});
  }
  if(request.method()!=='GET'){otherWrites++;return route.fulfill({status:500,json:{detail:'unexpected business write'}});}
  return route.fulfill({json:path.endsWith('/'+sid)?{session,baseline:null,actions:[]}:{sessions:[session]}});
 });
 try{await page.goto(url);await page.getByRole('heading',{name:'描述你想创建的 Agent',exact:true}).waitFor();await action({page,posts:()=>posts,otherWrites:()=>otherWrites});}finally{await context.close();}
}
async function send(page,message='创建面向新员工的公开答疑Agent。'){await page.getByLabel('本轮自然语言需求',{exact:true}).fill(message);await page.getByLabel('本次规划用户令牌',{exact:true}).fill('synthetic-current-token');await page.getByRole('button',{name:'发送需求并规划',exact:true}).click();}

test('HTTP合同：澄清来自持久结果，单次token只发header，未调用保存或确认',()=>fixture(async({page,posts,otherWrites})=>{
 await send(page);await page.getByText('这个Agent主要面向哪类用户？',{exact:true}).waitFor();assert.equal(posts(),1);assert.equal(otherWrites(),0);assert.equal(await page.getByLabel('本次规划用户令牌',{exact:true}).inputValue(),'');assert.equal(await page.getByLabel('本轮自然语言需求',{exact:true}).inputValue(),'');assert.ok(!await page.evaluate(()=>JSON.stringify(localStorage).includes('synthetic-current-token')));
 assert.equal(await page.getByLabel('本轮自然语言需求',{exact:true}).evaluate(e=>e===document.activeElement),true);
},async({route,request,history,setTurns})=>{if(request.method()==='GET')return route.fulfill({json:history()});assert.equal(request.headers()['x-ai-user-token'],'synthetic-current-token');const input=request.postDataJSON();assert.deepEqual(Object.keys(input).sort(),['expected_revision','message','request_id']);const row=turn(input);setTurns([row]);return route.fulfill({json:{turn:row,replayed:false}});}));

test('HTTP合同：丢响应后只读恢复planning，显式停止前不重发规划',()=>fixture(async({page,posts,otherWrites})=>{
 await send(page);await page.getByLabel('规划结果恢复',{exact:true}).waitFor();assert.equal(posts(),1);await page.getByRole('button',{name:'只读核对本轮规划',exact:true}).click();await page.getByRole('button',{name:'停止本轮规划',exact:true}).waitFor();assert.equal(posts(),1);assert.equal(await page.getByRole('button',{name:'发送需求并规划',exact:true}).isDisabled(),true);await page.getByRole('button',{name:'停止本轮规划',exact:true}).click();await page.getByText('已停止本轮继续产生提案；不代表模型推理已物理停止，不会重新派发。',{exact:true}).waitFor();assert.equal(posts(),2);assert.equal(otherWrites(),0);
},async({route,request,path,history,setTurns})=>{if(request.method()==='GET')return route.fulfill({json:history()});if(path.endsWith('/cancel'))return route.fulfill({json:{state:'cancelled',inference_physically_stopped:false}});setTurns([turn(request.postDataJSON(),'planning',null)]);return route.abort('failed');}));

test('HTTP合同：错租户历史不能投影或启用新规划',()=>fixture(async({page,posts})=>{
 await page.getByText('对话回执与当前会话不匹配，未采用返回内容。',{exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'发送需求并规划',exact:true}).isDisabled(),true);assert.equal(posts(),0);assert.equal(await page.getByText('PRIVATE_OTHER_TENANT',{exact:true}).count(),0);
},async({route,history})=>route.fulfill({json:{...history(),tenant_id:'other',turns:[turn({request_id:'private',message:'PRIVATE_OTHER_TENANT',expected_revision:0})]}})));

test('HTTP合同：同标签身份改变后迟到模型输出不展示，旧token已清空',()=>{
 let release,started;
 const received=new Promise(resolve=>started=resolve),gate=new Promise(resolve=>release=resolve);
 return fixture(async({page,posts})=>{
  await send(page);await received;await page.evaluate(()=>localStorage.setItem('console.operator',JSON.stringify({user:'bob',tenant:'default',role:'ADMIN'})));release();await page.getByText('对话权限已失效，旧会话与配置已清空，请重新读取。',{exact:true}).waitFor();assert.equal(await page.getByText('PRIVATE_LATE_MODEL_QUESTION',{exact:true}).count(),0);assert.equal(posts(),1);assert.ok(!await page.evaluate(()=>JSON.stringify(localStorage).includes('synthetic-current-token')));
 },async({route,request,history})=>{if(request.method()==='GET')return route.fulfill({json:history()});const input=request.postDataJSON();started();await gate;return route.fulfill({json:{turn:turn(input,'completed',{decision:'clarify',question:'PRIVATE_LATE_MODEL_QUESTION'}),replayed:false}});});
});

test('HTTP合同：模型不可用明确失败，不伪造提案、保存或自动重试',()=>fixture(async({page,posts,otherWrites})=>{
 await send(page);await page.getByText(/本轮没有可确认的新提案，也未因此保存草稿/).waitFor();assert.equal(posts(),1);assert.equal(otherWrites(),0);assert.equal(await page.getByRole('heading',{name:'待确认差异',exact:true}).count(),0);await page.getByRole('button',{name:'只读刷新对话',exact:true}).click();assert.equal(posts(),1);
},async({route,request,history,setTurns})=>{if(request.method()==='GET')return route.fulfill({json:history()});const row=turn(request.postDataJSON(),'failed',{decision:'unavailable',reason:'模型未取得准入'});setTurns([row]);return route.fulfill({json:{turn:row,replayed:false}});}));
