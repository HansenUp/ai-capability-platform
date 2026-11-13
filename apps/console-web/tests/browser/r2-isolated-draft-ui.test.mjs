/** HTTP-mocked page contracts; actual backend execution is covered separately. */
import {before,after,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;
before(async()=>engine=await browser());after(async()=>engine?.close());
const digest='a'.repeat(64),fingerprint='b'.repeat(64),runId='run_'+'c'.repeat(20);
const button=(p,name)=>p.getByRole('button',{name,exact:true});
async function fixture(fn,{config={tools:[],synthetic_rag:{}},lost=false,projectReceipt=false}={}){
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6000);let row=null,denySource=false;const writes=[];
 const version={agent_id:'draft-real-source',version:'1',system_prompt:'public synthetic',model_alias:'mock',harness:'mock',config,status:'draft',created_at:'2026-11-05T00:00:00Z'};
 await page.route('**/*',async route=>{const request=route.request(),path=new URL(request.url()).pathname;if(!/^\/(console|v1)\//.test(path))return route.continue();if(request.method()==='POST')writes.push({path,body:request.postDataJSON()});
 if(path==='/v1/workbench/identity')return route.fulfill({json:{protocol:'workbench-v1',auth_method:'user',subject:'human:alice',tenant_id:'default'}});
 if(path==='/console/agents')return route.fulfill({json:[version]});
 if(path.endsWith('/debug-readiness'))return route.fulfill({json:{agent_id:version.agent_id,version:'1',config_digest:digest}});
 if(path==='/console/draft-debug/attempts'&&request.method()==='GET')return route.fulfill({json:{protocol:'isolated-draft-debug-v1',active:row&&!row.acknowledged?row:null,other_workbench_active:false}});
 if(path==='/console/draft-debug/attempts'&&request.method()==='POST'){const body=request.postDataJSON();row={protocol:'isolated-draft-debug-v1',attempt_id:body.attempt_id,debug_id:'debug_abcdef',source_agent:version.agent_id,source_version:'1',snapshot_digest:digest,fingerprint,status:'PREPARED',revision:1,acknowledged:false,execution_mode:'local_real',formal_run:false,execution_started_at:null,result:{execution_mode:'local_real',external_effect:false}};return route.fulfill({json:row});}
 if(path.endsWith('/execute')){row={...row,status:'COMMITTED',revision:2,execution_started_at:'2026-11-05T00:00:00Z',result:{execution_mode:'local_real',external_effect:false,run_id:runId,snapshot_digest:digest,run_state:'completed',text:'actual synthetic tool result',usage:{input_tokens:4,output_tokens:6},elapsed_ms:3}};if(lost){lost=false;return route.abort();}return route.fulfill({json:row});}
 if(path.endsWith('/acknowledge')){row={...row,acknowledged:true,revision:3};return route.fulfill({json:row});}
 if(path==='/v1/runs/'+runId+'/events')return denySource?route.fulfill({status:403,json:{detail:'revoked'}}):route.fulfill({json:[{seq:1,type:'run.created',payload:{agent_id:version.agent_id,agent_version:'1',rollout:'isolated-draft:'+row.attempt_id}},{seq:2,type:'tool.result',payload:{tool:'ticket.get',status:'ok',output:{synthetic:true}}}]});
 if(path.endsWith('/events'))return route.fulfill({json:{debug_id:row.debug_id,snapshot_digest:digest,items:[]}});
 if(path.startsWith('/console/draft-debug/attempts/'))return route.fulfill({json:denySource&&projectReceipt?{...row,result:{execution_mode:'local_real',external_effect:false,run_id:runId,snapshot_digest:digest,content_available:false}}:row});
 return route.fulfill({status:404,json:{detail:'unconfigured contract'}});
 });
 try{await page.goto(profile.url+'/manage/draft-debug?agent=draft-real-source&version=1');await fn({page,writes,deny:()=>denySource=true});}finally{await context.close();}
}
async function ready(page){await page.getByLabel('草稿调试用户令牌',{exact:true}).fill('synthetic-user-token');await button(page,'核对调试用户身份').click();await button(page,'读取草稿快照').click();await page.getByText('快照 '+digest,{exact:true}).waitFor();await page.getByLabel('草稿执行模式',{exact:true}).selectOption('local_real');await page.getByRole('checkbox',{name:'确认使用真实执行器运行此冻结草稿，仅已启用的本地模型与合成工具，不发布',exact:true}).check();}
async function register(page){await button(page,'登记草稿试跑（尚未执行）').click();await button(page,'确认本次草稿调试操作').click();await button(page,'执行已登记草稿一次').waitFor();}
async function execute(page){await button(page,'执行已登记草稿一次').click();await button(page,'确认本次草稿调试操作').click();}
test('显式真实模式绕过Mock适配提示，实际来源读回与本人ACK后才给固化入口',()=>fixture(async({page,writes})=>{
 await ready(page);assert.equal(await page.getByRole('region',{name:'草稿执行范围',exact:true}).count(),0);await register(page);assert.equal(writes[0].body.execution_mode,'local_real');assert.equal(writes[0].body.mock_override,false);await execute(page);await page.getByText('actual synthetic tool result',{exact:true}).waitFor();assert.equal(await page.getByRole('link',{name:'将此真实隔离Run固化为评测用例',exact:true}).count(),0);await button(page,'读取真实隔离Run来源').click();await page.getByRole('region',{name:'真实隔离Run执行轨迹',exact:true}).getByText('#2 tool.result',{exact:true}).waitFor();await button(page,'本人确认调试回执').click();await button(page,'确认本次草稿调试操作').click();const link=page.getByRole('link',{name:'将此真实隔离Run固化为评测用例',exact:true});await link.waitFor();assert.equal(await link.getAttribute('href'),'/manage/evaluations?run='+runId+'&agent=draft-real-source&version=1');assert.equal(writes.some(w=>/publish|quality/.test(w.path)),false);
}));
test('真实执行丢响应只恢复原Run，来源撤权清输出与导航',()=>fixture(async({page,writes,deny})=>{
 await ready(page);await register(page);await execute(page);await page.getByRole('alert').waitFor();await button(page,'只读恢复原调试回执').click();await page.getByText('actual synthetic tool result',{exact:true}).waitFor();assert.equal(writes.filter(w=>w.path.endsWith('/execute')).length,1);assert.equal(await button(page,'执行已登记草稿一次').count(),0);await button(page,'读取真实隔离Run来源').click();await page.getByRole('region',{name:'真实隔离Run执行轨迹',exact:true}).waitFor();deny();await button(page,'读取真实隔离Run来源').click();await page.getByRole('alert').waitFor();assert.equal(await page.getByText('actual synthetic tool result',{exact:true}).count(),0);assert.equal(await page.getByRole('region',{name:'真实隔离Run执行轨迹',exact:true}).count(),0);
},{lost:true}));
test('真实模式写工具明确阻断，不登记不自动发布',()=>fixture(async({page,writes})=>{await ready(page);await page.getByRole('heading',{name:'此草稿超出真实隔离范围',exact:true}).waitFor();assert.equal(await button(page,'登记草稿试跑（尚未执行）').isDisabled(),true);assert.equal(writes.length,0);},{config:{tools:['mail.send']}}));

test('撤权回执仅保留收口元信息，清除旧输出和实际来源',()=>fixture(async({page,deny})=>{
 await ready(page);await register(page);await execute(page);await page.getByText('actual synthetic tool result',{exact:true}).waitFor();await button(page,'读取真实隔离Run来源').click();await page.getByRole('region',{name:'真实隔离Run执行轨迹',exact:true}).waitFor();deny();await button(page,'只读恢复原调试回执').click();await page.getByText('来源授权不可用，旧输出与来源已清空；仅保留本人操作回执。',{exact:true}).waitFor();assert.equal(await page.getByText('actual synthetic tool result',{exact:true}).count(),0);assert.equal(await page.getByRole('region',{name:'真实隔离Run执行轨迹',exact:true}).count(),0);assert.equal(await page.getByRole('link',{name:'将此真实隔离Run固化为评测用例',exact:true}).count(),0);assert.equal(await button(page,'本人确认调试回执').isEnabled(),true);
},{projectReceipt:true}));
