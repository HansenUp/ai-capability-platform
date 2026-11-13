/** Mounted intercepted HTTP lifecycle only; no real native cancellation or business mutation. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {browser,profile} from './support.mjs';
const sid='a'.repeat(64),tid='b'.repeat(32),rid='run-http-handoff',definition='c'.repeat(64),basis='d'.repeat(64);
const agent='agent-'+sid.slice(0,32),session={id:sid,agent_id:agent,version:'1',revision:2,pending_action_id:null};
const pins={planner_manifest_digest:'bb1403251f973ae203327befe5d940d8d8ec296d1a7040aa10935f2ffcdcb25e',planner_resource_contract_digest:'1b26c06ed9794b48b721f136c1a461fa5a61430138cf20349729770f5757c5d4'};
test('cancelled original START reply cannot unmount pending same-Run stop recovery; explicit open hands off',{
 timeout:45000,skip:process.env.BUILDER_CANCEL_HANDOFF_HTTP!=='1',
},async t=>{
 const out=process.env.H8_BUILDER_EVIDENCE;await mkdir(out,{recursive:true});
 const engine=await browser(),context=await engine.newContext({viewport:{width:390,height:844}});
 t.after(async()=>{await context.close();await engine.close();});
 await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',tenant:'default',role:'ADMIN'})));
 const page=await context.newPage();page.setDefaultTimeout(8000);
 let input=null,startRelease,stopRelease,stopEnteredResolve,stopped=false,detailReads=0;
 const originalGate=new Promise(r=>startRelease=r),stopGate=new Promise(r=>stopRelease=r),stopEntered=new Promise(r=>stopEnteredResolve=r);
 const record={scope:'Intercepted HTTP mounted lifecycle; NOT native/PID/real cancel evidence',writes:[],reads:[],failed_requests:[]};
 page.on('requestfailed',r=>record.failed_requests.push({path:new URL(r.url()).pathname,failure:r.failure()?.errorText}));
 function turn(){return {id:tid,request_id:'start-'+input.request_id,state:'cancelled',input:{request_id:'start-'+input.request_id,message:input.message,expected_revision:0,planning_mode:'managed-runtime-v1'},result:null,created_at:'2026-11-09T03:00:00Z'};}
 function startResult(){return {protocol:'builder-conversation-start-v1',request_id:input.request_id,session_id:sid,tenant_id:'default',user_id:'alice',agent_id:agent,version:'1',state:'failed',session,turn:turn(),replayed:false};}
 function scope(){return {session_id:sid,turn_id:tid,turn_request_id:'start-'+input.request_id,tenant_id:'default',user_id:'alice',target_agent_id:agent,target_version:'1',run_id:rid,definition_digest:definition,agent_version:'managed-builder-v13',planning_policy:'builder-managed-tool-decision-v21',...pins};}
 function preview(){return {protocol:'builder-cancelled-stop-preview-v1',scope:scope(),turn_state:'cancelled',status:'verified_current_read',runtime_state:stopped?'canceled':'working',eligible:!stopped,basis_digest:basis,authorizes_new_run:false,inference_physically_stopped:false};}
 await page.route('**/*',async route=>{
  const r=route.request(),p=new URL(r.url()).pathname,method=r.method();
  if(!p.startsWith('/console/')){if(method==='GET')return route.continue();record.writes.push({path:p,method,nonmock_blocked:true});return route.abort('blockedbyclient');}
  if(method==='GET')record.reads.push(p);else record.writes.push({path:p,method});
  if(p==='/console/builder/conversation-starts'&&method==='POST'){
   assert.equal(record.writes.length,1);input=r.postDataJSON();assert.equal(input.planning_mode,'managed-runtime-v1');assert.equal(r.headers()['x-ai-user-token'],'start-token');
   await originalGate;return route.fulfill({json:startResult()});
  }
  if(input&&p==='/console/builder/conversation-starts/'+input.request_id+'/managed-events'&&method==='GET')return route.fulfill({json:{protocol:'builder-managed-process-v1',scope:{tenant_id:'default',user_id:'alice',session_id:sid,request_id:input.request_id,turn_request_id:'start-'+input.request_id,turn_id:tid,agent_id:agent,version:'1',startup_request_id:input.request_id},phase:'terminal',turn_state:'cancelled',managed_run:{run_id:rid,agent_id:'platform-builder-http',version:'managed-builder-v13',definition_digest:definition,state:stopped?'canceled':'working',last_seq:0,...pins},items:[],next_seq:0,complete:true,outcome:null}});
  if(p==='/console/builder/sessions/'+sid+'/conversation/'+tid+'/stop-recovery'){
   if(method==='GET'){assert.equal(r.headers()['x-ai-user-token'],stopped?'terminal-read-token':'preview-token');return route.fulfill({json:preview()});}
   if(method==='POST'){
    assert.deepEqual(r.postDataJSON(),{confirmed:true,run_id:rid,definition_digest:definition,basis_digest:basis});assert.equal(r.headers()['x-ai-user-token'],'stop-new-token');
    assert.equal(record.writes.length,2);stopEnteredResolve();await stopGate;stopped=true;
    return route.fulfill({json:{...preview(),protocol:'builder-cancelled-stop-result-v1',stop_requested:true,idempotent_terminal:false}});
   }
  }
  if(method!=='GET')return route.abort('blockedbyclient');
  if(p==='/console/builder/sessions/'+sid){detailReads++;return route.fulfill({json:{session,baseline:null,actions:[]}});}
  if(p==='/console/builder/sessions/'+sid+'/conversation')return route.fulfill({json:{protocol:'builder-conversation-v1',session_id:sid,tenant_id:'default',user_id:'alice',turns:[turn()],complete:true}});
  if(p==='/console/builder/sessions')return route.fulfill({json:{sessions:[]}});
  if(p==='/console/agents')return route.fulfill({json:[]});
  return route.fulfill({json:{}});
 });
 const button=n=>page.getByRole('button',{name:n,exact:true}),token=()=>page.getByLabel('本次原运行核对／停止用户令牌',{exact:true});
 try{
  await page.goto(profile.url+'/manage/builder-assistant');
  await page.getByRole('checkbox',{name:'使用受管工具循环（实验模式，尚未准出）',exact:true}).check();
  await page.getByLabel('想创建什么 Agent',{exact:true}).fill('HTTP lifecycle synthetic demand, not a native case');
  await page.getByLabel('本次直接搭建用户令牌',{exact:true}).fill('start-token');await button('描述需求并开始搭建').click();
  await page.getByRole('heading',{name:'受管Builder工具过程',exact:true}).waitFor();
  await page.getByRole('checkbox',{name:'本次持续只读更新至终态，最长90秒',exact:true}).uncheck();
  await page.getByLabel('本次工具过程用户令牌',{exact:true}).fill('process-token');await button('读取原请求工具过程').click();
  await token().waitFor();await token().fill('preview-token');await button('只读核对原运行').click();
  await button('再次请求停止同一原运行').waitFor();assert.equal(await token().inputValue(),'');
  await token().fill('stop-new-token');await button('再次请求停止同一原运行').click();
  await page.getByRole('checkbox',{name:'我已核对原运行，明确要求再次停止它。',exact:true}).check();
  await button('确认再次停止原运行').click();await stopEntered;
  assert.equal(await token().inputValue(),'');assert.equal(detailReads,0);
  startRelease();await page.getByRole('button',{name:'打开已分配的搭建会话',exact:true}).waitFor();
  await page.getByText('已取得初始规划停止回执，未创建Agent；可以进入已分配会话继续配置。',{exact:true}).waitFor();
  assert.equal(new URL(page.url()).searchParams.has('session'),false);assert.equal(detailReads,0);
  assert.equal(await token().count(),1);assert.equal(await token().isDisabled(),true);
  assert.equal(record.failed_requests.some(r=>r.path.endsWith('/stop-recovery')),false);
  const stopResponse=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/stop-recovery')&&r.request().method()==='POST');stopRelease();await stopResponse;
  await page.getByText('已向同一原运行请求停止。请只读核对后续状态；此回执不证明物理进程已停止。',{exact:true}).waitFor();
  await token().fill('terminal-read-token');await button('只读核对原运行').click();
  await page.getByText('已读取原运行的执行器终态。',{exact:true}).waitFor();assert.equal(await token().inputValue(),'');
  assert.equal(await button('再次请求停止同一原运行').count(),0);assert.equal(detailReads,0);
  assert.equal(record.writes.length,2);assert.equal(record.failed_requests.some(r=>r.path.endsWith('/stop-recovery')),false);
  await button('打开已分配的搭建会话').click();await page.waitForURL(u=>u.searchParams.get('session')===sid);assert.equal(detailReads,1);
  assert.equal(record.writes.length,2);record.pass=true;record.handoff_only_after_explicit_open=true;record.stop_not_aborted=true;
  const storage=await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]));for(const secret of ['start-token','process-token','preview-token','stop-new-token','terminal-read-token'])assert.equal(storage.includes(secret),false);
 }catch(e){record.error=e.message;throw e;}finally{startRelease();stopRelease();await writeFile(join(out,'live.json'),JSON.stringify(record,null,2)+'\n');}
});
