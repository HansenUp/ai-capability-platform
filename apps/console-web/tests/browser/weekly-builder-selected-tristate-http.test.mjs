/** Actual SFC/Router product pages (form + assistant) with controlled HTTP only: no real service, model, Run or quality execution. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {join} from 'node:path';
import {ownedBrowser} from './owned-browser.mjs';
const require=createRequire(new URL('../../package.json',import.meta.url)),{parse,compileScript,compileStyle}=require('vue/compiler-sfc'),esbuild=createRequire(require.resolve('vite'))('esbuild');
async function bundle(){
 const styles=[],plugin={name:'actual-scoped-sfc',setup(build){build.onLoad({filter:/\.vue$/},async args=>{const {descriptor}=parse(await readFile(args.path,'utf8')),id='data-v-'+createHash('sha256').update(args.path).digest('hex').slice(0,12),scoped=descriptor.styles.some(s=>s.scoped);for(const style of descriptor.styles){const css=compileStyle({source:style.content,filename:args.path,id,scoped:!!style.scoped});assert.deepEqual(css.errors,[]);styles.push(css.code);}let script=compileScript(descriptor,{id,inlineTemplate:true,templateOptions:{compilerOptions:{scopeId:scoped?id:undefined}}}).content;if(scoped)script=script.replace('export default','const __typed_sfc__ =')+'\n__typed_sfc__.__scopeId='+JSON.stringify(id)+';export default __typed_sfc__;';return {contents:script,loader:'ts',resolveDir:new URL('.','file://'+args.path).pathname};});}};
 const result=await esbuild.build({stdin:{contents:`import A from './src/views/AgentBuilder.vue';import B from './src/views/BuilderAssistant.vue';import {createApp,h} from 'vue';import {createRouter,createWebHistory,RouterView} from 'vue-router';const router=createRouter({history:createWebHistory(),routes:[{path:'/manage/builder',component:A},{path:'/manage/builder-assistant',component:B},{path:'/:pathMatch(.*)*',component:A}]});createApp({render:()=>h(RouterView)}).use(router).mount('#app');`,resolveDir:new URL('../../',import.meta.url).pathname,loader:'js'},bundle:true,write:false,format:'iife',platform:'browser',define:{'process.env.NODE_ENV':'"production"','import.meta.env':'{}'},plugins:[plugin]});
 return {code:result.outputFiles[0].text,css:styles.join('\n')};
}
const AGENT='p1b-tristate-new-20261111',VERSION='1',PROMPT='P1-B 三态显式选择页面工程，不执行模型。',EXTENSION={keep_null:null,keep_false:false,keep_zero:0,keep_array:[null,false,0,'完整原文']},SESSION='p1b-session-1';
const rowFor=(revision,config)=>({agent_id:AGENT,version:VERSION,status:'draft',revision,system_prompt:PROMPT,model_alias:'default-chat',harness:'mock',config,eval_ref:null,eval_run_ref:null,canary:{percent:0,allowlist:[]},tenant:'default'});
test('390 actual form/assistant explicit selected tri-state, human confirm, same-revision readback and unsupported->none',{
 skip:process.env.WEEKLY_BUILDER_SELECTED_TRISTATE_HTTP!=='1',timeout:180000,
},async t=>{
 const dir=process.env.H8_BUILDER_EVIDENCE;assert.ok(dir);await mkdir(dir,{recursive:true});
 const {code,css}=await bundle(),platform=await readFile(new URL('../../src/platform.css',import.meta.url),'utf8'),pw=await import(process.env.PLAYWRIGHT_MODULE||'playwright'),chromium=pw.chromium??pw.default?.chromium,browser=await ownedBrowser(chromium,{channel:'chrome',headless:true});let context,page;
 const record={case_id:'P1B-TRISTATE-SAVE',scope:'Actual AgentBuilder/BuilderAssistant SFC + Router + controlled HTTP stubs. No real service, model, Run, ToolBroker or quality execution; zero-side-effect counts at server are parent-owned.',writes:[],requests:[],checks:[],page_states:[],form_reads:[],session_reads:[],zero_side_effect:{run_dispatches:0,quality_calls:0,draft_debug_calls:0}};
 const flush=()=>writeFile(join(dir,'live.json'),JSON.stringify(record,null,2)+'\n');
 t.after(async()=>{try{await context?.close();}finally{await browser.close();await flush();}});
 let row=null,actions=[],session={id:SESSION,agent_id:AGENT,version:VERSION,revision:0,pending_action_id:null};
 const meta=()=>({id:SESSION,agent_id:AGENT,version:VERSION,revision:row?.revision??0,pending_action_id:session.pending_action_id});
 context=await browser.newContext({viewport:{width:390,height:960}});await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({tenant:'default',user:'alice',role:'ADMIN'})));
 page=await context.newPage();page.setDefaultTimeout(15000);
 await page.route('**/*',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(!path.startsWith('/console/'))return route.fulfill({contentType:'text/html',body:'<meta name="viewport" content="width=device-width,initial-scale=1"><style>'+platform+css+'body{padding:16px}</style><div id="app"></div><script>'+code+'</script>'});
  record.requests.push(request.method()+' '+path);
  if(/\/v1\/|draft-debug|quality|captures|regressions/.test(path)){record.zero_side_effect.run_dispatches+=1;return route.fulfill({status:500,json:{detail:'P1-B must not dispatch runs or quality calls'}});}
  if(path==='/console/agents'&&request.method()==='GET'){if(row)record.form_reads.push({revision:row.revision,system_prompt:row.system_prompt,model_alias:row.model_alias,harness:row.harness,config:row.config});return route.fulfill({json:row?[row]:[]});}
  if(path==='/console/agents'&&request.method()==='POST'){const body=request.postDataJSON();record.writes.push({step:body.config.tools?.length?'form-selected':'form-none',body});if(body.expected_revision!==(row?.revision??0))return route.fulfill({status:409,json:{detail:'stale revision'}});row=rowFor((row?.revision??0)+1,body.config);return route.fulfill({status:201,json:row});}
  if(path==='/console/builder/sessions'&&request.method()==='GET')return route.fulfill({json:{sessions:row?[meta()]:[]}});
  if(path==='/console/builder/sessions/'+SESSION&&request.method()==='GET'){if(row)record.session_reads.push({revision:row.revision,system_prompt:row.system_prompt,model_alias:row.model_alias,harness:row.harness,config:row.config});return route.fulfill({json:{session:meta(),baseline:row,actions}});}
  if(path==='/console/builder/sessions/'+SESSION+'/conversation')return route.fulfill({json:{protocol:'builder-conversation-v1',session_id:SESSION,tenant_id:'default',user_id:'alice',complete:true,turns:[]}});
  if(path==='/console/builder/sessions/'+SESSION+'/proposals'&&request.method()==='POST'){const body=request.postDataJSON();record.writes.push({step:'assistant-proposal',body});const action={id:'act-1',request_id:body.request_id,state:'pending',payload_digest:'b'.repeat(64),payload:{message:body.message,call:{expected_revision:body.expected_revision,arguments:body.draft}},diff:[{field:'config',before:row.config,after:body.draft.config}],expires_at:'2026-11-11T23:59:59Z'};actions=[action];session.pending_action_id='act-1';return route.fulfill({status:201,json:{action}});}
  if(path==='/console/builder/sessions/'+SESSION+'/actions/act-1/confirm'&&request.method()==='POST'){const body=request.postDataJSON();record.writes.push({step:'assistant-human-confirm',body});const action=actions[0];assert.equal(body.payload_digest,action.payload_digest);row=rowFor(row.revision+1,action.payload.call.arguments.config);actions=[{...action,state:'completed',result:row}];session.pending_action_id=null;return route.fulfill({json:{action:{...action,state:'completed'}}});}
  return route.fulfill({status:404,json:{detail:'Outside P1-B controlled scope'}});
 });
 const url=(path)=>'http://127.0.0.1:9785'+path,builder=()=>url('/manage/builder?'+new URLSearchParams({agent:AGENT,version:VERSION})),assistant=()=>url('/manage/builder-assistant?session='+SESSION);
 const mode=()=>page.getByLabel('工具使用方式',{exact:true}),save=()=>page.getByRole('button',{name:'保存草稿',exact:true}),next=()=>page.getByRole('button',{name:'下一步',exact:true});
 const advanced=async()=>{const field=page.getByLabel('原始扩展配置 JSON',{exact:true});if(!await field.isVisible())await page.getByText('高级配置（保留扩展字段）',{exact:true}).click();return field;};
 const shot=async(name)=>{assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);await page.screenshot({path:join(dir,name+'-390.png'),fullPage:true});const control=page.locator('select[aria-label="工具使用方式"]');record.page_states.push({name,url:page.url(),mode:await control.count()?await control.inputValue():null,visible_text:(await page.locator('body').innerText()).slice(0,1200)});await flush();};
 try{
  // 1) New object created by the product page only.
  await page.goto(url('/manage/builder'));
  for(const [label,value] of Object.entries({'Agent ID':AGENT,'版本':VERSION,'Agent 名称':'P1B 三态','所属部门':'平台','Owner':'alice'}))await page.getByLabel(label,{exact:true}).fill(value);
  await next().click();await page.getByLabel('系统提示词',{exact:true}).fill(PROMPT);await page.getByLabel('Harness',{exact:true}).fill('mock');
  await (await advanced()).fill(JSON.stringify({data_class:'public',tools:[],extension:EXTENSION},null,2));
  await next().click();
  assert.equal(await mode().inputValue(),'none');
  assert.equal(await page.locator('select[aria-label="工具使用方式"] option[value="selected"]').isDisabled(),false,'selected must be an explicit selectable option');
  // 2) Explicit selected with an empty list is incomplete, never silently saved.
  await mode().selectOption('selected');
  assert.equal(await mode().inputValue(),'selected');
  await next().click();
  await page.getByRole('alert').filter({hasText:'至少勾选一个具体工具'}).waitFor();
  assert.equal(record.writes.length,0,'empty selected list must not save');
  record.checks.push({kind:'explicit-selected-requires-tools',writes:record.writes.length});
  // 3) Explicit per-tool checkboxes then human confirmation card.
  await page.getByLabel('selected 具体工具显式选择',{exact:true}).getByRole('checkbox',{name:/ticket\.get/}).check();
  await page.getByLabel('selected 具体工具显式选择',{exact:true}).getByRole('checkbox',{name:/ticket\.search/}).check();
  await next().click();
  await save().click();
  const card=page.getByLabel('保存前三态与工具清单确认',{exact:true});
  await card.waitFor();
  assert.match(await card.innerText(),/显式选择具体工具（selected）/);assert.match(await card.innerText(),/ticket\.get \/ ticket\.search/);
  assert.equal(record.writes.length,0,'save must wait for the human tri-state confirmation');
  await shot('form-selected-before-confirm');
  await card.getByRole('button',{name:'确认按此三态保存',exact:true}).click();
  await page.getByRole('status').filter({hasText:'服务端回读 revision 1'}).waitFor();
  const r1=record.writes[0].body;assert.equal(record.writes.length,1);
  assert.deepEqual(r1.config.tools,['ticket.get','ticket.search']);assert.equal(r1.expected_revision,0);assert.deepEqual(r1.config.extension,EXTENSION);assert.equal(r1.config.data_class,'public');
  assert.equal(row.revision,1);assert.deepEqual(row.config.tools,['ticket.get','ticket.search']);
  await shot('form-selected-readback-r1');
  // 4) Fresh server GET readback through the page.
  await page.goto(builder());await page.getByLabel('搭建步骤',{exact:true}).getByRole('button').nth(2).click();
  assert.equal(await mode().inputValue(),'selected');assert.deepEqual(JSON.parse(await (await advanced()).inputValue()).tools,['ticket.get','ticket.search']);
  for(const id of ['ticket.get','ticket.search'])assert.equal(await page.getByLabel('selected 具体工具显式选择',{exact:true}).getByRole('checkbox',{name:new RegExp(id.replace('.','\\.'))}).isChecked(),true);
  record.checks.push({kind:'fresh-GET-readback',revision:row.revision,tool_mode:'selected',tools:row.config.tools});
  // 5) Dual entry: assistant reads the same revision and saves only after human confirmation.
  await page.goto(assistant());await page.getByRole('heading',{name:'服务端草稿',exact:true}).waitFor();
  assert.equal(await mode().inputValue(),'selected');
  await page.getByRole('status').filter({hasText:'服务端读回工具三态：显式选择具体工具（selected） · 工具 ticket.get / ticket.search'}).waitFor();
  record.checks.push({kind:'dual-entry-same-revision',revision:row.revision,session_baseline_revision:row.revision,tool_mode:'selected',effective_tools:row.config.tools});
  const sameRevision=(list)=>list.filter(entry=>entry.revision===row.revision);
  const formSnapshot=sameRevision(record.form_reads).at(-1),sessionSnapshot=sameRevision(record.session_reads).at(-1);
  assert.ok(formSnapshot&&sessionSnapshot,'both entries must read the same server revision');
  for(const key of ['system_prompt','model_alias','harness','config'])assert.deepEqual(sessionSnapshot[key],formSnapshot[key],'dual entry full4 must match at one revision');
  record.checks.push({kind:'dual-entry-full4-equal',revision:row.revision,fields:['system_prompt','model_alias','harness','config'],form:formSnapshot,session:sessionSnapshot});
  await shot('assistant-selected-r1');
  await page.getByRole('button',{name:'生成待确认提案',exact:true}).click();
  const proposal=page.getByLabel('待确认差异',{exact:true});await proposal.waitFor();
  assert.match(await proposal.innerText(),/本次确认工具三态：显式选择具体工具（selected） · 工具 ticket\.get \/ ticket\.search/);
  assert.equal(record.writes.filter(write=>write.step==='assistant-human-confirm').length,0,'no automatic confirmation');
  await proposal.getByText('查看完整待确认配置',{exact:true}).click();
  await proposal.getByRole('button',{name:'确认保存草稿',exact:true}).click();
  await page.waitForFunction(()=>document.body.innerText.includes('服务端读回工具三态：显式选择具体工具（selected）'));
  assert.equal(row.revision,2);assert.deepEqual(row.config.tools,['ticket.get','ticket.search']);
  // 6) Form re-read at the assistant-saved revision: same tool mode/effective tools/full4.
  const assistantBaseline={revision:2,config:row.config,system_prompt:row.system_prompt,model_alias:row.model_alias,harness:row.harness};
  await page.goto(builder());await page.getByLabel('搭建步骤',{exact:true}).getByRole('button').nth(2).click();
  assert.equal(await mode().inputValue(),'selected');assert.deepEqual(JSON.parse(await (await advanced()).inputValue()).tools,assistantBaseline.config.tools);
  record.checks.push({kind:'dual-entry-after-assistant-save',revision:2,form_tool_mode:'selected',form_effective_tools:assistantBaseline.config.tools,assistant_effective_tools:assistantBaseline.config.tools});
  await shot('form-selected-r2-after-assistant');
  // 7) Unsupported tools: explicit change back to none (no silent conversion), human confirm, revision+1.
  await page.goto(builder());await page.getByLabel('搭建步骤',{exact:true}).getByRole('button').nth(2).click();
  await mode().selectOption('none');await next().click();await save().click();
  const noneCard=page.getByLabel('保存前三态与工具清单确认',{exact:true});await noneCard.waitFor();
  assert.match(await noneCard.innerText(),/不使用业务工具（显式空列表）/);assert.equal(record.writes.length,3,'none save must also wait for human tri-state confirmation');
  await noneCard.getByRole('button',{name:'确认按此三态保存',exact:true}).click();
  await page.getByRole('status').filter({hasText:'服务端回读 revision 3'}).waitFor();
  const r3=record.writes[3].body;assert.deepEqual(r3.config.tools,[]);assert.equal(r3.expected_revision,2);assert.equal(row.revision,3);assert.deepEqual(row.config.extension,EXTENSION);
  await page.goto(builder());await page.getByLabel('搭建步骤',{exact:true}).getByRole('button').nth(2).click();
  assert.equal(await mode().inputValue(),'none');assert.deepEqual(JSON.parse(await (await advanced()).inputValue()).tools,[]);
  await shot('form-none-r3');
  assert.deepEqual(record.writes.map(write=>write.step),['form-selected','assistant-proposal','assistant-human-confirm','form-none']);
  assert.equal(record.zero_side_effect.run_dispatches,0);
  record.status='PASS_CONTROLLED_HTTP';record.final_revision=row.revision;record.ended_at=new Date().toISOString();
 }catch(error){record.status='FAILED';record.error=String(error);try{await page.screenshot({path:join(dir,'failure-390.png'),fullPage:true});}catch{}throw error;}finally{await flush();}
});
