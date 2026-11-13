import {before,after,test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile,mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {setTimeout} from 'node:timers/promises';
import {browser,profile,apply} from './support.mjs';
let engine,tokens;
const operator={'X-Console-User':'alice','X-Console-Role':'TENANT_ADMIN','X-Console-Tenant':'default'};
before(async()=>{engine=await browser();tokens=JSON.parse(await readFile(profile.tokens,'utf8'));});
after(async()=>engine?.close());
async function checked(response,status){assert.equal(response.status(),status,await response.text());return response.json();}
async function terminal(page,id){for(let i=0;i<100;i++){const row=await checked(await page.request.get(profile.runtime+'/v1/runs/'+id,{headers:{Authorization:'Bearer '+tokens.alice}}),200);if(['completed','failed','canceled'].includes(row.state))return row;await setTimeout(50);}throw new Error('synthetic Run did not finish');}
async function records(page,id){return checked(await page.request.get(profile.runtime+'/v1/runs/'+id+'/events',{headers:{Authorization:'Bearer '+tokens.alice}}),200);}
test('真实闭环：选择知识/数据固定版本→保存→带本人许可发布→原子模型版本运行→实际输入计量→撤权拒绝',async()=>{
 const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));const page=await context.newPage();page.setDefaultTimeout(10000);
 const id='r2-next-'+crypto.randomUUID().slice(0,8),admin={Authorization:'Bearer '+tokens.resource_admin};
 try{
  const resources=[];
  for(const [kind,title,content] of [['knowledge','项目说明','R2_KNOWLEDGE_MARKER version-one'],['dataset','合成明细',JSON.stringify([{label:'R2_DATASET_MARKER',amount:12}])]]){
   resources.push(await checked(await page.request.post(profile.runtime+'/admin/resource-versions',{headers:admin,data:{kind,resource_id:id+'-'+kind,version:'1',title,content,synthetic:true,subjects:['human:alice']}}),201));
  }
  const config={tools:['echo'],model_versions:{'r2-fixed-model':tokens.r2_model_pin},context_metering:{max_input_tokens:100000,limits:{retrieval:20000}},presentation:{name:'授权资源助理',department:'研发',owner:'alice'},extension:{retained:true}};
  await checked(await page.request.post(profile.url+'/console/agents',{headers:operator,data:{agent_id:id,version:'1',harness:'litellm',model_alias:'r2-fixed-model',system_prompt:'根据授权资料回答。',config}}),201);
  await page.goto(profile.url+'/manage/builder?agent='+id+'&version=1');await page.getByRole('button',{name:/3.*能力配置/}).click();await page.getByLabel('目录用户访问令牌',{exact:true}).fill(tokens.alice);await page.getByRole('button',{name:'读取授权知识与数据版本',exact:true}).click();
  for(const label of [/知识库 · 项目说明/,/数据集 · 合成明细/])await page.getByRole('checkbox',{name:label}).check();
  await page.getByRole('button',{name:/4.*发布范围/}).click();await page.getByRole('button',{name:'保存草稿',exact:true}).click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
  let rows=await checked(await page.request.get(profile.url+'/console/agents',{headers:operator}),200);const saved=rows.find(row=>row.agent_id===id);assert.equal(saved.status,'draft');assert.equal(saved.config.resource_mounts.length,2);assert.deepEqual(saved.config.extension,{retained:true});assert.deepEqual(saved.config.model_versions,config.model_versions);
  for(const resource of resources)assert.ok(saved.config.resource_mounts.some(m=>m.kind===resource.kind&&m.version==='1'&&m.sha256===resource.sha256));
  // A newer resource version never silently changes the frozen Agent reference.
  await checked(await page.request.post(profile.runtime+'/admin/resource-versions',{headers:admin,data:{kind:'knowledge',resource_id:resources[0].resource_id,version:'2',title:'项目说明新版本',content:'R2_NEW_VERSION_ONLY',synthetic:true,subjects:['human:alice']}}),201);
  await page.goto(profile.url+'/manage/releases?agent='+id+'&version=1');await page.getByLabel('资源发布用户令牌',{exact:true}).fill(tokens.alice);await page.getByLabel('灰度比例',{exact:true}).fill('100');await page.getByLabel('显式确认开发态评测通过（非真实评测验收）',{exact:true}).check();await page.getByRole('button',{name:'检查并发布',exact:true}).click();await page.getByRole('button',{name:'确认执行上述变更',exact:true}).click();await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();
  rows=await checked(await page.request.get(profile.url+'/console/agents',{headers:operator}),200);assert.equal(rows.find(row=>row.agent_id===id).status,'published');
  const started=await checked(await page.request.post(profile.runtime+'/v1/runs',{headers:{Authorization:'Bearer '+tokens.alice},data:{agent_id:id,input:[{role:'user',content:'请读取本版本授权材料'}]}}),202);
  assert.equal((await terminal(page,started.run_id)).state,'completed');const events=await records(page,started.run_id),request=events.find(e=>e.type==='model.request').payload,response=events.find(e=>e.type==='model.response').payload;
  const output=JSON.parse(response.text);assert.equal(output.knowledge_marker_seen,true);assert.equal(output.dataset_marker_seen,true);assert.equal(output.provider_model,'synthetic/model-version-1');assert.equal(request.model_version.status,'locked');assert.deepEqual(request.model_version.pin,tokens.r2_model_pin);assert.equal(request.context_metering.schema,'actual-request-context-v1');assert.equal(request.context_metering.total.status,'estimated');assert.ok(request.context_metering.partitions.retrieval.tokens>0);assert.equal(request.resource_mounts.length,2);assert.ok(!JSON.stringify(request).includes(tokens.alice));
  await page.goto(profile.url+'/manage/runs');await page.getByLabel('访问令牌',{exact:true}).fill(tokens.alice);await page.getByRole('button',{name:'应用读取身份并清空旧数据',exact:true}).click();await page.getByLabel('Run ID',{exact:true}).fill(started.run_id);await page.getByRole('button',{name:'读取指定 Run',exact:true}).click();await page.getByRole('button',{name:'读取检查点与运行诊断',exact:true}).click();const meter=page.getByRole('region',{name:'实际模型输入上下文',exact:true});await meter.waitFor();assert.match(await meter.innerText(),/估算/);assert.match(await meter.innerText(),/挂载与检索内容/);
  if(process.env.PROTOTYPE_EVIDENCE){await mkdir(process.env.PROTOTYPE_EVIDENCE,{recursive:true});await meter.screenshot({path:join(process.env.PROTOTYPE_EVIDENCE,'actual-context-meter.png')});}
  await page.goto(profile.url+'/manage/debug?run='+started.run_id);await apply(page,tokens.alice);await page.getByLabel('Run ID',{exact:true}).fill(started.run_id);await page.getByRole('button',{name:'读取 Run 与待办卡片',exact:true}).click();const debugMeter=page.getByRole('region',{name:'实际模型输入上下文',exact:true});await debugMeter.waitFor();assert.match(await debugMeter.innerText(),/估算/);assert.match(await debugMeter.innerText(),/分区独立向上取整/);
  await checked(await page.request.put(profile.runtime+'/admin/resource-versions/knowledge/'+resources[0].resource_id+'/1/access',{headers:admin,data:{subjects:[]}}),200);
  const blocked=await checked(await page.request.post(profile.runtime+'/v1/runs',{headers:{Authorization:'Bearer '+tokens.alice},data:{agent_id:id,input:[{role:'user',content:'撤权后不可读取'}]}}),202);assert.equal((await terminal(page,blocked.run_id)).state,'failed');const denied=await records(page,blocked.run_id);assert.ok(denied.some(e=>e.type==='run.error'&&e.payload.code==='RESOURCE_UNAVAILABLE'));assert.ok(!denied.some(e=>e.type==='model.request'));
  assert.equal(await page.evaluate(t=>JSON.stringify(localStorage).includes(t)||JSON.stringify(sessionStorage).includes(t),tokens.alice),false);
 }finally{await context.close();}
});
