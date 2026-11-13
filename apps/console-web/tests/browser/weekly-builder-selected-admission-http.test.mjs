/** Actual AgentBuilder/DraftDebug SFC + controlled HTTP engineering for selected execution admission; no real model/backend writes. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
const canonical=v=>Array.isArray(v)?'['+v.map(canonical).join(',')+']':v!==null&&typeof v==='object'?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}':JSON.stringify(v);
const digest=v=>createHash('sha256').update(canonical(v)).digest('hex');
test('frozen admission contract renders allow/deny/unwired; deny hides fake binding and blocks DraftDebug registration; allow keeps entry',{
 skip:process.env.WEEKLY_BUILDER_SELECTED_ADMISSION_HTTP!=='1',timeout:120000,
},async t=>{
 const {browser,profile}=await import('./support.mjs');
 const dir=process.env.WEEKLY_SELECTED_ADMISSION_EVIDENCE;assert.ok(dir);await mkdir(dir,{recursive:true});
 const engine=await browser();let context;
 t.after(async()=>{try{await context?.close();}finally{await engine.close();}});
 context=await engine.newContext({viewport:{width:390,height:960}});await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',tenant:'default',role:'ADMIN'})));
 const page=await context.newPage();page.setDefaultTimeout(15000);
 const agent='weekly-sel-admission-http',credential='public-engineering-current-token';
 const records={scope:'Actual SFC/Router controlled HTTP engineering; frozen selected-admission-v1 contract (200 {protocol,admission{decision:"admitted",tools[]},console_binding,flags}; deny HTTP 403 {detail:"REVOKED: ...",code:"REVOKED"}; no legacy top-level decision/tool-level deny/checked_at); no database/Run/native or product-case completion claim',writes:[],reads:[],unexpected:[],admission_reads:[],compat_reads:0,agent_list_reads:0};
 let saved=null,admissionMode='deny',serial=0;
 const safe=value=>String(value).replaceAll(credential,'[redacted-engineering-token]');
 const savedRow=()=>({agent_id:agent,version:'1',tenant:'default',status:'draft',revision:2,system_prompt:'Public synthetic selected admission engineering only.',model_alias:'default-chat',harness:'mock',config:{tools:['ticket.get','ticket.search']},eval_run_ref:null,canary:{percent:0,allowlist:[]}});
 await page.route('**/*',async route=>{const req=route.request(),url=new URL(req.url()),path=url.pathname;if(!/^\/(console|v1)\//.test(path))return route.continue();
  if(req.method()==='GET'&&path==='/console/agents'){records.agent_list_reads++;records.reads.push({method:'GET',path});saved??=savedRow();return route.fulfill({json:[saved]});}
  if(req.method()==='GET'&&path==='/console/agents/'+agent+'/versions/1/tool-compatibility'){
   assert.ok(saved,'compatibility read before any saved row');if(req.headers()['x-ai-user-token']!==credential)throw new Error('Explicit current engineering token missing for compatibility read');
   const payload=Object.fromEntries(['system_prompt','model_alias','harness','config'].map(k=>[k,saved[k]]));
   const reply={protocol:'builder-tool-compatibility-v1',profile:'bounded-local-text-v1',agent_id:agent,version:'1',tenant_id:'default',subject:'human:alice',config_digest:digest(payload),tool_mode:'selected',effective_tools:['ticket.get','ticket.search'],configuration_support:{status:'unsupported',reason_codes:['LOCAL_TEXT_REQUIRES_EXPLICIT_NO_TOOLS']},current_authorization:{status:'verified_current_read',tools:[{name:'ticket.get',schema_digest:'c'.repeat(64),decision:'allow'},{name:'ticket.search',schema_digest:'c'.repeat(64),decision:'allow'}]},catalog_digest:digest({revision:saved.revision,payload}),authorizes_actions:false,quality_eligible:false,executes_actions:false,snapshot_guaranteed:false,console_binding:{revision:saved.revision,status:'draft',session_revision:null}};
   records.compat_reads++;return route.fulfill({json:reply});
  }
  if(req.method()==='GET'&&path==='/console/agents/'+agent+'/versions/1/selected-admission'){
   if(req.headers()['x-ai-user-token']!==credential)throw new Error('Explicit current engineering token missing for admission read');
   records.admission_reads.push(admissionMode);
   if(admissionMode==='unrouted')return route.fulfill({status:404,json:{detail:'Controlled engineering: admission endpoint not routed'}});
   if(admissionMode==='deny')return route.fulfill({status:403,json:{detail:'REVOKED: 工具授权已撤回（撤权），请重新授权后重读',code:'REVOKED'}});
   // 冻结契约200：admission嵌套判定+console_binding+资格旗标；无顶层decision/工具级deny/checked_at
   return route.fulfill({json:{protocol:'selected-admission-v1',agent_id:agent,version:'1',tenant_id:'default',subject:'human:alice',
    config_digest:digest({system_prompt:saved.system_prompt,model_alias:saved.model_alias,harness:saved.harness,config:saved.config}),catalog_digest:digest({revision:saved.revision,payload:saved.config}),
    admission:{decision:'admitted',reason_code:null,tools:[{name:'ticket.get',schema_digest:'c'.repeat(64),decision:'allow'},{name:'ticket.search',schema_digest:'d'.repeat(64),decision:'allow'}]},
    executes_actions:true,quality_eligible:true,authorizes_actions:false,effective_tools:['ticket.get','ticket.search'],tool_mode:'selected',
    console_binding:{revision:saved.revision,status:'draft',session_revision:null}}});
  }
  if(req.method()==='GET'&&path==='/console/agents/'+agent+'/versions/1/debug-readiness'){const payload=Object.fromEntries(['system_prompt','model_alias','harness','config'].map(k=>[k,saved[k]]));return route.fulfill({json:{agent_id:agent,version:'1',config_digest:digest(payload)}});}
  if(req.method()==='GET'&&path==='/v1/workbench/identity')return route.fulfill({json:{protocol:'workbench-v1',auth_method:'user',subject:'human:alice',tenant_id:'default'}});
  if(req.method()==='GET'&&path==='/console/draft-debug/attempts')return route.fulfill({json:{protocol:'isolated-draft-debug-v1',other_workbench_active:false,active:null}});
  if(req.method()!=='GET')records.writes.push({method:req.method(),path});
  records.unexpected.push({method:req.method(),path});return route.fulfill({status:404,json:{detail:'Controlled engineering endpoint absent'}});
 });
 try{
  await page.goto(profile.url+'/manage/builder?agent='+agent+'&version=1');
  const panel=page.getByLabel('已保存版本工具兼容核对',{exact:true});await panel.waitFor();
  await panel.getByLabel('本次工具兼容核对用户令牌',{exact:true}).fill(credential);
  const compatReply=page.waitForResponse(r=>r.request().method()==='GET'&&new URL(r.url()).pathname.endsWith('/tool-compatibility'));
  await panel.getByRole('button',{name:'只读核对工具兼容与当前授权',exact:true}).click();assert.equal((await compatReply).status(),200);
  const result=panel.getByLabel('本次工具兼容核对结果',{exact:true});await result.waitFor();
  const resultText=await result.innerText();
  assert.match(resultText,/工具声明：显式选择工具/);assert.match(resultText,/工具许可：本次读取的所选工具许可通过/);
  assert.match(resultText,/文本配置支持：许可与执行资格分离，见执行准入状态/);
  assert.ok(!resultText.includes('当前文本流程未支持'),'ticket.* selected no longer shows the generic unsupported wording');
  const admission=panel.getByLabel('selected执行准入状态',{exact:true});await admission.waitFor();
  const readAdmission=async()=>{await admission.getByLabel('本次执行准入读取用户令牌',{exact:true}).fill(credential);const reply=page.waitForResponse(r=>r.request().method()==='GET'&&new URL(r.url()).pathname.endsWith('/selected-admission'));await admission.getByRole('button',{name:'读取selected执行准入状态',exact:true}).click();const response=await reply,raw=await response.text();await writeFile(join(dir,String(++serial)+'-admission-'+admissionMode+'.txt'),safe(raw),{flag:'wx',mode:0o600});assert.equal(response.status(),{deny:403,allow:200,unrouted:404}[admissionMode]);return admission.innerText();};
  const denied=await readAdmission();
  assert.match(denied,/整体判定：拒绝/);assert.match(denied,/工具授权已撤回（撤权）/);
  assert.ok(!denied.includes('绑定 revision'),'deny projection must not render a fake binding revision');
  assert.ok(!denied.includes('ticket.get · '),'frozen deny carries no tool-level rows');
  assert.ok(!denied.includes('整体判定：可执行'),'deny must not render an overall executable claim');
  admissionMode='allow';const allowed=await readAdmission();
  assert.match(allowed,/整体判定：可执行/);assert.match(allowed,/绑定 revision 2/);
  assert.ok(!allowed.includes('准入服务未接'));
  admissionMode='unrouted';const unwired=await readAdmission();
  assert.match(unwired,/准入服务未接：当前未取得执行准入判定，不视为通过/);assert.ok(!unwired.includes('整体判定：'),'unwired endpoint must not fake an admission decision');
  await page.screenshot({path:join(dir,'builder-admission-390.png'),fullPage:true});

  await page.goto(profile.url+'/manage/draft-debug?agent='+agent+'&version=1');
  await page.getByLabel('草稿调试用户令牌',{exact:true}).fill(credential);
  await page.getByRole('button',{name:'核对调试用户身份',exact:true}).click();
  await page.getByRole('status').filter({hasText:'用户身份已核对'}).waitFor();
  await page.getByLabel('草稿执行模式',{exact:true}).selectOption('local_real');
  await page.getByRole('button',{name:'读取草稿快照',exact:true}).click();
  await page.getByText('已读取保存快照。',{exact:false}).waitFor();
  const debugAdmission=page.getByLabel('selected执行准入状态',{exact:true});await debugAdmission.waitFor();
  assert.match(await debugAdmission.innerText(),/ticket\.get、ticket\.search/);
  admissionMode='deny';
  await page.getByRole('button',{name:'读取执行准入状态',exact:true}).click();
  await page.getByRole('status').filter({hasText:'执行准入拒绝'}).waitFor();
  const deniedPanel=await debugAdmission.innerText();
  assert.match(deniedPanel,/整体判定：拒绝/);assert.match(deniedPanel,/工具授权已撤回（撤权）/);
  assert.ok(!deniedPanel.includes('绑定 revision'),'DraftDebug deny must not render a fake binding revision');
  const inputBox=page.getByLabel('草稿调试输入',{exact:true});await inputBox.fill('请查询合成工单');
  await page.getByRole('checkbox',{name:/确认使用真实执行器运行此冻结草稿/}).check();
  await page.getByRole('button',{name:'登记草稿试跑（尚未执行）',exact:true}).click();
  const blocked=page.getByRole('alert').filter({hasText:'执行准入被拒绝'});
  await blocked.waitFor();
  assert.match(await blocked.innerText(),/工具授权已撤回/);
  assert.equal(await page.getByRole('alertdialog',{name:'草稿调试操作确认'}).count(),0,'deny must block registering the attempt');
  assert.equal(await inputBox.inputValue(),'请查询合成工单','input scene is preserved on admission deny');
  assert.deepEqual(records.writes,[],'no write request leaves the page on the deny path');
  admissionMode='allow';
  await page.getByRole('button',{name:'读取执行准入状态',exact:true}).click();
  await page.getByRole('status').filter({hasText:'已读取执行准入判定（绑定 revision 2）'}).waitFor();
  assert.match(await debugAdmission.innerText(),/整体判定：可执行/);assert.match(await debugAdmission.innerText(),/绑定 revision 2/);
  await page.getByRole('button',{name:'登记草稿试跑（尚未执行）',exact:true}).click();
  await page.getByRole('alertdialog',{name:'草稿调试操作确认'}).waitFor();
  await page.getByRole('button',{name:'取消本次确认',exact:true}).click();
  await page.getByRole('alertdialog',{name:'草稿调试操作确认'}).waitFor({state:'hidden'});
  assert.deepEqual(records.writes,[],'confirmation cancelled locally; no attempt POST was sent');
  assert.deepEqual(records.admission_reads,['deny','allow','unrouted','deny','allow']);
  assert.equal(records.compat_reads,1);assert.equal(records.agent_list_reads,2);
  assert.deepEqual(records.unexpected,[],'no unexpected endpoint was contacted');
  records.status='PASS_HTTP_ENGINEERING_FROZEN_ADMISSION_CONTRACT';
  await page.screenshot({path:join(dir,'draft-debug-admission-390.png'),fullPage:true});
 }catch(error){records.status='FAIL_HTTP_ENGINEERING';records.error=safe(error);records.alerts=(await page.getByRole('alert').allTextContents()).map(safe);await page.screenshot({path:join(dir,'failure-390.png'),fullPage:true,timeout:5000}).catch(()=>{});throw new Error(records.error);}finally{await writeFile(join(dir,'selected-admission-engineering.json'),JSON.stringify(records,null,2)+'\n',{flag:'wx',mode:0o600});}
});
