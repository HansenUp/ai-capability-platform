/** Actual AgentBuilder SFC + controlled HTTP engineering, no real model/backend writes. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
const canonical=v=>Array.isArray(v)?'['+v.map(canonical).join(',')+']':v!==null&&typeof v==='object'?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}':JSON.stringify(v);
const digest=v=>createHash('sha256').update(canonical(v)).digest('hex');
test('first saved HTTP response mounts compatibility immediately and next save replaces r1 with r2 without navigation',{
 skip:process.env.WEEKLY_BUILDER_SECTION48_FIRST_SAVE_HTTP!=='1',timeout:120000,
},async t=>{
 const {browser,profile}=await import('./support.mjs');
 const dir=process.env.WEEKLY_SECTION48_FIRST_SAVE_EVIDENCE;assert.ok(dir);await mkdir(dir,{recursive:true});
 const engine=await browser();let context;
 t.after(async()=>{try{await context?.close();}finally{await engine.close();}});
 context=await engine.newContext({viewport:{width:390,height:960}});await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',tenant:'default',role:'ADMIN'})));
 const page=await context.newPage();page.setDefaultTimeout(15000);
 const agent='section48-first-save-http',credential='public-engineering-current-token',records={scope:'Actual SFC/Router controlled HTTP engineering; no database/Run/native or product-case completion claim',posts:[],reads:[],unexpected:[],saved_rows:[],compatibility:[]};let saved=null,agentListReads=0,serial=0;
 const safe=value=>String(value).replaceAll(credential,'[redacted-engineering-token]');
 await page.route('**/*',async route=>{const req=route.request(),url=new URL(req.url()),path=url.pathname;if(!/^\/(console|v1)\//.test(path))return route.continue();
  if(req.method()==='GET'&&path==='/console/agents'){agentListReads++;records.reads.push({method:'GET',path});return route.fulfill({json:saved?[saved]:[]});}
  if(req.method()==='POST'&&path==='/console/agents'){
   const body=req.postDataJSON();assert.equal(body.agent_id,agent);assert.equal(body.version,'1');assert.equal(body.expected_revision,saved?.revision??0);assert.deepEqual(body.config.tools,[]);assert.equal(body.config.x_section48.value,saved?2:1);
   records.posts.push({method:'POST',path,expected_revision:body.expected_revision,body_digest:digest(body)});
   saved={agent_id:agent,version:'1',tenant:'default',status:'draft',revision:(saved?.revision??0)+1,system_prompt:body.system_prompt,model_alias:body.model_alias,harness:body.harness,config:structuredClone(body.config),eval_run_ref:null,canary:{percent:100,allowlist:[]}};
   records.saved_rows.push(structuredClone(saved));return route.fulfill({status:201,json:saved});
  }
  if(req.method()==='GET'&&path==='/console/agents/'+agent+'/versions/1/tool-compatibility'){
   assert.ok(saved);if(req.headers()['x-ai-user-token']!==credential)throw new Error('Explicit current engineering token missing');assert.equal(url.search,'');
   const payload=Object.fromEntries(['system_prompt','model_alias','harness','config'].map(k=>[k,saved[k]]));const reply={protocol:'builder-tool-compatibility-v1',profile:'bounded-local-text-v1',agent_id:agent,version:'1',tenant_id:'default',subject:'human:alice',config_digest:digest(payload),tool_mode:'none',effective_tools:[],configuration_support:{status:'supported_configuration',reason_codes:[]},current_authorization:{status:'not_applicable',tools:[]},catalog_digest:digest({revision:saved.revision,payload}),authorizes_actions:false,quality_eligible:false,executes_actions:false,snapshot_guaranteed:false,console_binding:{revision:saved.revision,status:saved.status,session_revision:null}};
   records.compatibility.push({path,revision:saved.revision,config_digest:reply.config_digest,catalog_digest:reply.catalog_digest});return route.fulfill({json:reply});
  }
  records.unexpected.push({method:req.method(),path});return route.fulfill({status:404,json:{detail:'Controlled engineering endpoint absent'}});
 });
 const b=name=>page.getByRole('button',{name,exact:true}),step=n=>page.getByLabel('搭建步骤',{exact:true}).getByRole('button').nth(n-1).click();
 async function advanced(){const input=page.getByLabel('原始扩展配置 JSON',{exact:true});if(!await input.isVisible())await page.getByText('高级配置（保留扩展字段）',{exact:true}).click();return input;}
 async function readCompatibility(revision){const panel=page.getByLabel('已保存版本工具兼容核对',{exact:true});await panel.waitFor();await panel.getByLabel('本次工具兼容核对用户令牌',{exact:true}).fill(credential);const reply=page.waitForResponse(r=>r.request().method()==='GET'&&new URL(r.url()).pathname.endsWith('/tool-compatibility'));await panel.getByRole('button',{name:'只读核对工具兼容与当前授权',exact:true}).click();const response=await reply,raw=await response.text();await writeFile(join(dir,String(++serial)+'-compatibility-r'+revision+'.txt'),safe(raw),{flag:'wx',mode:0o600});assert.equal(response.status(),200);const value=JSON.parse(raw);assert.equal(value.console_binding.revision,revision);await panel.getByLabel('本次工具兼容核对结果',{exact:true}).waitFor();await panel.getByText('核对范围与指纹',{exact:true}).click();await panel.getByText(value.catalog_digest,{exact:true}).waitFor();assert.equal(await panel.getByLabel('本次工具兼容核对用户令牌',{exact:true}).inputValue(),'');return value;}
 async function save(revision){const reply=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/console/agents');await b('保存草稿').click();const response=await reply,raw=await response.text();await writeFile(join(dir,String(++serial)+'-save-r'+revision+'.txt'),safe(raw),{flag:'wx',mode:0o600});assert.equal(response.status(),201);assert.equal(JSON.parse(raw).revision,revision);await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();}
 try{
  await page.goto(profile.url+'/manage/builder');const originalURL=page.url();for(const [name,value]of Object.entries({'Agent ID':agent,'版本':'1','Agent 名称':'首次保存工程','所属部门':'合成测试','Owner':'alice'}))await page.getByLabel(name,{exact:true}).fill(value);assert.equal(await page.getByLabel('已保存版本工具兼容核对',{exact:true}).count(),0);
  await b('下一步').click();await page.getByLabel('系统提示词',{exact:true}).fill('Public synthetic first-save SFC engineering only.');await page.getByLabel('Harness',{exact:true}).fill('mock');await(await advanced()).fill(JSON.stringify({tools:[],x_section48:{value:1}}));await b('下一步').click();await b('下一步').click();await save(1);assert.equal(page.url(),originalURL);assert.equal(agentListReads,1,'No reload is permitted to make the first card appear');const r1=await readCompatibility(1);
  await step(2);await(await advanced()).fill(JSON.stringify({...saved.config,x_section48:{value:2}}));await page.getByLabel('本次工具兼容核对结果',{exact:true}).waitFor({state:'hidden'});await b('下一步').click();await b('下一步').click();await save(2);assert.equal(page.url(),originalURL);assert.equal(agentListReads,1);const r2=await readCompatibility(2);assert.notEqual(r1.config_digest,r2.config_digest);assert.notEqual(r1.catalog_digest,r2.catalog_digest);
  assert.deepEqual(records.posts.map(x=>x.expected_revision),[0,1]);assert.deepEqual(records.compatibility.map(x=>x.revision),[1,2]);assert.deepEqual(records.saved_rows.map(x=>x.config.x_section48.value),[1,2]);assert.deepEqual(records.unexpected,[]);records.status='PASS_HTTP_ENGINEERING_FIRST_AND_SECOND_SAVE';records.no_navigation_reload=true;await page.screenshot({path:join(dir,'first-save-r2-390.png'),fullPage:true});
 }catch(error){records.status='FAIL_HTTP_ENGINEERING';records.error=safe(error);records.alerts=(await page.getByRole('alert').allTextContents()).map(safe);await page.screenshot({path:join(dir,'failure-390.png'),fullPage:true,timeout:5000}).catch(()=>{});throw new Error(records.error);}finally{await writeFile(join(dir,'first-save-engineering.json'),JSON.stringify(records,null,2)+'\n',{flag:'wx',mode:0o600});}
});
