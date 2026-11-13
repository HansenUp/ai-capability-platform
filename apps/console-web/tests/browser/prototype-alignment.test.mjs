import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdir,readFile} from 'node:fs/promises';
import {join} from 'node:path';
import {browser,profile,apply,phase} from './support.mjs';
let engine,tokens;
const evidence=process.env.PROTOTYPE_EVIDENCE;
const headers={'X-Console-User':'ops','X-Console-Role':'TENANT_ADMIN','X-Console-Tenant':'default'};
before(async()=>{engine=await browser();tokens=JSON.parse(await readFile(profile.tokens,'utf8'));if(evidence)await mkdir(evidence,{recursive:true});const response=await fetch(profile.url+'/console/agents',{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify({agent_id:'prototype-catalog-source',version:'1',harness:'mock',config:{tools:['echo'],extension:{retained:true}}})});assert.equal(response.status,201);});
after(async()=>engine?.close());
async function screen(page,name){if(evidence)await page.screenshot({path:join(evidence,name+'.png'),fullPage:false});}
async function scenario(fn){const context=await engine.newContext();const page=await context.newPage();page.setDefaultTimeout(6000);const errors=[];page.on('pageerror',e=>errors.push(e.message));try{await fn(page);assert.deepEqual(errors,[]);}finally{await context.close();}}
async function finish(page){await page.getByRole('button',{name:'预览本人确认收口',exact:true}).click();await page.getByRole('button',{name:'确认收口此回执',exact:true}).click();}
async function build(page,id){
 await page.goto(profile.url+'/manage/builder');await page.getByLabel('Agent 名称',{exact:true}).fill('客服助理');await page.getByLabel('Agent ID',{exact:true}).fill(id);await page.getByLabel('所属部门',{exact:true}).fill('售后服务部');await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByLabel('系统提示词',{exact:true}).fill('你是客服助理，按服务手册给出简洁答复。');await page.getByRole('button',{name:'下一步',exact:true}).click();
}
const id='prototype-ui-'+Date.now();
test('设计基线：八域导航、域内模块与待建设说明可达，浏览不执行写操作',()=>scenario(async page=>{
 const writes=[];page.on('request',r=>{if(r.method()!=='GET'&&r.url().includes('/console/'))writes.push(r.url());});
 await page.goto(profile.url+'/manage/agents');await page.getByRole('heading',{name:'Agent 列表',exact:true}).waitFor();assert.equal(await page.getByRole('navigation',{name:'产品域导航',exact:true}).getByRole('link').count(),8);
 await screen(page,'01-agent-list');await page.getByLabel('搜索原型模块',{exact:true}).fill('模型接入');await page.locator('.module-search-results').getByRole('link',{name:/模型接入/}).click();await page.getByRole('heading',{name:'模型接入',exact:true}).waitFor();
 await page.getByRole('navigation',{name:'产品域导航',exact:true}).getByRole('link',{name:'模型网关',exact:true}).click();await page.getByRole('heading',{name:'模型接入',exact:true}).waitFor();assert.equal(await page.getByRole('navigation',{name:'域内导航',exact:true}).getByRole('link').count(),6);await page.getByText('当前模块尚无完整产品页面。',{exact:false}).waitFor();assert.deepEqual(writes,[]);
}));
test('四步搭建：逐步校验、实时预览、保存真实草稿、范围独立确认、发布后审计留痕',()=>scenario(async page=>{
 await page.goto(profile.url+'/manage/builder');await page.getByRole('button',{name:/4.*发布范围/}).click();await page.getByRole('alert').filter({hasText:'请填写'}).waitFor();
 await build(page,id);await page.getByText('高级配置（保留扩展字段）',{exact:true}).click();await page.getByLabel('原始扩展配置 JSON',{exact:true}).fill(JSON.stringify({tools:['echo']}));await screen(page,'02-builder-capabilities');await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByLabel('可见组织 / 部门',{exact:true}).fill('support');await page.getByRole('button',{name:'保存草稿',exact:true}).click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
 const saved=await (await page.request.get(profile.url+'/console/agents',{headers})).json();const draft=saved.find(r=>r.agent_id===id);assert.equal(draft.status,'draft');assert.equal(draft.config.presentation.department,'售后服务部');assert.deepEqual(draft.config.release_scope.groups,['support']);assert.deepEqual(draft.config.tools,['echo']);
 await page.getByRole('link',{name:'前往评测与发布',exact:true}).click();await page.getByRole('heading',{name:new RegExp(id+'@1')}).waitFor();
 const writes=[];page.on('request',r=>{if(r.method()!=='GET'&&r.url().includes('/console/'))writes.push(r.url());});
 await page.getByRole('button',{name:'预览应用门户范围',exact:true}).click();await page.getByRole('button',{name:'取消变更',exact:true}).click();assert.equal(writes.length,0);
 await page.getByRole('button',{name:'预览应用门户范围',exact:true}).click();await page.getByRole('button',{name:'确认执行上述变更',exact:true}).click();await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();assert.equal(writes.length,1);
 await page.getByLabel('显式确认开发态评测通过（非真实评测验收）',{exact:true}).check();await screen(page,'03-release-gate');await page.getByRole('button',{name:'检查并发布',exact:true}).click();await page.getByRole('button',{name:'确认执行上述变更',exact:true}).click();await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();assert.equal(writes.length,2);
 const published=await (await page.request.get(profile.url+'/console/agents',{headers})).json();assert.equal(published.find(r=>r.agent_id===id).status,'published');
 await page.goto(profile.url+'/manage/audit');await page.getByLabel('对象',{exact:true}).fill(id+'@1');await page.getByRole('button',{name:'查询审计记录',exact:true}).click();await page.getByRole('cell',{name:'agent.publish',exact:true}).waitFor();await screen(page,'04-release-audit');
}));
test('Agent列表：名称、Owner、部门、状态筛选；复制发布快照不会覆盖原版本',()=>scenario(async page=>{
 await page.goto(profile.url+'/manage/agents');await page.getByRole('cell').filter({hasText:id}).first().waitFor();await page.getByLabel('搜索名称或编号',{exact:true}).fill('客服助理');await page.getByLabel('部门筛选',{exact:true}).selectOption('售后服务部');await page.getByLabel('状态筛选',{exact:true}).selectOption('draft');assert.equal(await page.locator('tbody tr').count(),0);await page.getByLabel('状态筛选',{exact:true}).selectOption('published');assert.equal(await page.locator('tbody tr').count(),1);await screen(page,'05-filtered-agent-list');await page.getByRole('link',{name:'复制新版本',exact:true}).click();await page.getByRole('status').filter({hasText:'已复制发布快照'}).waitFor();assert.equal(await page.getByLabel('版本',{exact:true}).inputValue(),'');assert.equal(await page.getByLabel('Agent 名称',{exact:true}).inputValue(),'客服助理');
}));
test('四步搭建：离开未保存表单提示，用户取消后保留输入',()=>scenario(async page=>{
 await page.goto(profile.url+'/manage/builder');await page.getByLabel('Agent 名称',{exact:true}).fill('未保存配置');let dialogs=0;page.on('dialog',async dialog=>{dialogs++;await dialog.dismiss();});await page.getByRole('link',{name:'返回列表',exact:true}).click();assert.equal(dialogs,1);assert.equal(await page.getByLabel('Agent 名称',{exact:true}).inputValue(),'未保存配置');
}));
test('四步搭建：断连后变更未知，禁止自动重发并提供只读核对',()=>scenario(async page=>{
 await build(page,'unknown-save-'+Date.now());await page.getByRole('button',{name:'下一步',exact:true}).click();let writes=0;await page.route('**/console/agents',async route=>{if(route.request().method()==='POST'){writes++;return route.abort();}return route.continue();});await page.getByRole('button',{name:'保存草稿',exact:true}).click();await page.getByRole('alert').filter({hasText:'未自动重试'}).waitFor();assert.equal(await page.getByRole('button',{name:'保存草稿',exact:true}).isDisabled(),true);assert.equal(writes,1);await page.getByRole('button',{name:'只读核对保存状态',exact:true}).click();await page.getByRole('status').filter({hasText:'继续保持写入锁'}).waitFor();assert.equal(await page.getByRole('button',{name:'保存草稿',exact:true}).isDisabled(),true);assert.equal(writes,1);
}));
test('列表鉴权失败清空旧数据，普通角色无法保存新草稿',()=>scenario(async page=>{
 await page.goto(profile.url+'/manage/agents');await page.getByRole('cell').filter({hasText:id}).first().waitFor();await page.route('**/console/agents',route=>route.fulfill({status:403,json:{detail:'denied'}}));await page.getByRole('button',{name:'刷新列表',exact:true}).click();await page.getByRole('alert').waitFor();assert.equal(await page.locator('tbody tr').count(),0);await page.context().addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'viewer',role:'USER',tenant:'default'})));await page.goto(profile.url+'/manage/builder');await page.getByRole('button',{name:'下一步',exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'下一步',exact:true}).isDisabled(),true);
}));
test('调试台：真实Run登记、执行、回执确认与输出诊断，复用写账本',()=>scenario(async page=>{
 await page.goto(profile.url+'/manage/debug?agent=s12-workbench');await apply(page,tokens.alice);await page.getByRole('button',{name:'使用发布页 Agent（不创建任务）',exact:true}).click();await page.getByLabel('消息',{exact:true}).fill('prototype debug message');await page.getByRole('button',{name:'登记新 Run（尚未创建）',exact:true}).click();await page.getByRole('button',{name:'确认执行已登记创建一次',exact:true}).click();await page.getByRole('button',{name:'预览本人确认收口',exact:true}).waitFor();const runId=await page.getByLabel('Run ID',{exact:true}).inputValue();await finish(page);await phase(page,runId,'completed',tokens.alice);await page.getByRole('region',{name:'执行诊断',exact:true}).waitFor();await screen(page,'06-debug-output');const events=await (await page.request.get(profile.runtime+'/v1/runs/'+runId+'/events',{headers:{Authorization:'Bearer '+tokens.alice}})).json();assert.equal(events.filter(e=>e.type==='run.created').length,1);
}));
for(const action of ['approve','reject'])test('审批中心：他人'+action+'、精确参数绑定、执行一次、回执与同Run事件可追溯',()=>scenario(async page=>{
 const response=await page.request.post(profile.runtime+'/v1/runs',{headers:{Authorization:'Bearer '+tokens.alice},data:{agent_id:'s12-workbench',input:[{role:'user',content:'S12_E2E_APPROVAL_THEN_INPUT'}]}});assert.equal(response.status(),202);const runId=(await response.json()).run_id;
 await page.goto(profile.url+'/manage/approvals');await apply(page,tokens.bob);await page.getByRole('button',{name:'读取待审批队列',exact:true}).click();await page.getByRole('region',{name:'待审批队列',exact:true}).getByRole('cell',{name:runId,exact:true}).waitFor();await page.getByLabel('Run ID',{exact:true}).fill(runId);await phase(page,runId,'auth-required',tokens.bob);await screen(page,'07-approval-card-'+action);await page.getByRole('button',{name:action==='approve'?'预览批准':'预览拒绝',exact:true}).click();await page.getByRole('button',{name:'确认登记一次',exact:true}).click();await page.getByRole('button',{name:action==='approve'?'确认执行已登记批准一次':'确认执行已登记拒绝一次',exact:true}).click();await finish(page);await phase(page,runId,action==='approve'?'input-required':'failed',tokens.bob);const events=await (await page.request.get(profile.runtime+'/v1/runs/'+runId+'/events',{headers:{Authorization:'Bearer '+tokens.alice}})).json();assert.equal(events.filter(e=>e.type===(action==='approve'?'tool.approved':'tool.rejected')).length,1);assert.equal(events.filter(e=>e.type==='tool.executed').length,action==='approve'?1:0);assert.deepEqual(await page.evaluate(()=>[localStorage.length,sessionStorage.length]),[0,0]);
}));
test('搭建修改已有草稿保留扩展字段，结构化工具与元信息落库正确',()=>scenario(async page=>{
 await page.goto(profile.url+'/manage/builder?agent=prototype-catalog-source&version=1');await page.getByLabel('Agent 名称',{exact:true}).fill('扩展字段保留测试');await page.getByLabel('所属部门',{exact:true}).fill('研发');await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByLabel('系统提示词',{exact:true}).fill('保持已有扩展字段。');await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByText('已有引用，当前查询未核验',{exact:false}).waitFor();await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByRole('button',{name:'保存草稿',exact:true}).click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();const rows=await (await page.request.get(profile.url+'/console/agents',{headers})).json();assert.deepEqual(rows.find(r=>r.agent_id==='prototype-catalog-source').config.extension,{retained:true});
}));
test('不兼容已有配置阻止静默覆盖，不发保存请求',()=>scenario(async page=>{
 let writes=0;page.on('request',r=>{if(r.method()==='POST'&&r.url().includes('/console/agents'))writes++;});
 const version={agent_id:'invalid-config',version:'1',status:'draft',system_prompt:'test',model_alias:'default-chat',harness:'mock',canary:{percent:100,allowlist:[]},config:{tools:['echo'],skills:'unsupported'}};
 await page.route('**/console/agents',route=>route.fulfill({json:[version]}));await page.goto(profile.url+'/manage/builder?agent=invalid-config&version=1');await page.getByRole('alert').filter({hasText:'Skill 引用不兼容'}).waitFor();assert.equal(await page.getByRole('button',{name:'下一步',exact:true}).isDisabled(),true);assert.equal(writes,0);
}));
test('窄屏：导航可横向滚动、表格局部滚动，主体无横向溢出',()=>scenario(async page=>{
 await page.setViewportSize({width:390,height:844});await page.goto(profile.url+'/manage/agents');await page.getByRole('heading',{name:'Agent 列表',exact:true}).waitFor();await screen(page,'08-mobile-agents');assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
}));
