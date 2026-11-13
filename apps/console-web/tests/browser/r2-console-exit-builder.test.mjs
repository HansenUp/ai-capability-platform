/** HTTP-mocked page acceptance for Console agents/builder; actual workflows are verified separately. */
import {before,after,test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const row=(id,name,status='draft',version='1')=>({agent_id:id,version,status,revision:1,system_prompt:'公开合成人设',model_alias:'default-chat',harness:'mock',config:{presentation:{name,department:'研发',owner:'alice'},extension:{keep:true}},eval_run_ref:null,canary:{percent:0,allowlist:[]}});
async function fixture(action,{rows=[],status=200,role='TENANT_ADMIN'}={}){
 const context=await engine.newContext();await context.addInitScript(op=>localStorage.setItem('console.operator',JSON.stringify(op)),{user:'alice',tenant:'default',role});const page=await context.newPage();page.setDefaultTimeout(7000);const writes=[];let current={rows,status};
 await page.route('**/console/agents',route=>{if(route.request().method()!=='GET'){writes.push(route.request().postDataJSON());return route.fulfill({status:500,json:{detail:'unexpected mutation'}});}return route.fulfill({status:current.status,json:current.status===200?current.rows:{detail:'private backend diagnostic'}});});
 try{await action({page,writes,change:value=>current=value});}finally{await context.close();}
}
async function picture(page,name){if(!process.env.R2_CONSOLE_EXIT_SHOTS)return;await mkdir(process.env.R2_CONSOLE_EXIT_SHOTS,{recursive:true});await page.screenshot({path:join(process.env.R2_CONSOLE_EXIT_SHOTS,name+'.png'),fullPage:true});}
const names=page=>page.locator('tbody tr td:nth-child(2) strong').allTextContents();
test('名称排序遵循显示名称，ID/版本为稳定次序且无写请求',()=>fixture(async({page,writes})=>{
 await page.goto(profile.url+'/manage/agents');await page.getByText('共 3 个 Agent · 4 个版本',{exact:true}).waitFor();
 assert.deepEqual(await names(page),['Alpha','Alpha','Middle','Zulu']);
 assert.deepEqual(await page.locator('tbody tr td:nth-child(2) small').allTextContents(),['z-id · v2','z-id · v1','m-id · v1','a-id · v1']);
 await page.getByRole('combobox',{name:/^排序/}).selectOption('status');assert.equal((await names(page)).length,4);assert.equal(writes.length,0);await picture(page,'a-agents-name-sort-1280');
},{rows:[row('a-id','Zulu'),row('z-id','Alpha','draft','1'),row('m-id','Middle'),row('z-id','Alpha','draft','2')]}));
test('真正空列表与拒绝读取保持不同出口，重读不显示私有诊断',()=>fixture(async({page,writes,change})=>{
 await page.goto(profile.url+'/manage/agents');await page.getByRole('heading',{name:'当前身份下没有可见 Agent',exact:true}).waitFor();
 change({rows:[],status:403});await page.getByRole('button',{name:'刷新列表',exact:true}).click();await page.getByRole('heading',{name:'当前身份未取得读取权限',exact:true}).waitFor();assert.equal(await page.getByRole('heading',{name:'当前身份下没有可见 Agent',exact:true}).count(),0);assert.equal(await page.getByText('private backend diagnostic',{exact:true}).count(),0);assert.equal(writes.length,0);await picture(page,'a-agents-denied-1280');
}));
test('USER只读身份不显示新建/编辑入口或允许批次选择',()=>fixture(async({page,writes})=>{
 await page.goto(profile.url+'/manage/agents');await page.getByText('readonly · v1',{exact:true}).waitFor();assert.equal(await page.getByRole('link',{name:'新建 Agent',exact:true}).count(),0);assert.equal(await page.getByRole('link',{name:'编辑草稿',exact:true}).count(),0);assert.equal(await page.getByLabel('选择版本 readonly@1',{exact:true}).isDisabled(),true);assert.equal(writes.length,0);
},{rows:[row('readonly','Readonly')],role:'USER'}));
test('列表窄屏保持主体宽度和键盘可达的局部表格',()=>fixture(async({page,writes})=>{
 await page.setViewportSize({width:390,height:844});await page.goto(profile.url+'/manage/agents');const table=page.getByLabel('Agent版本表，可横向滚动',{exact:true});await table.waitFor();await table.focus();assert.equal(await table.evaluate(node=>node===document.activeElement),true);await page.keyboard.press('ArrowRight');assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));assert.equal(writes.length,0);await picture(page,'a-agents-keyboard-390');
},{rows:[row('long-id-'.repeat(6),'合成助理名称'.repeat(5))]}));
test('四步向导键盘切步、原文保留、范围意向及预览不伪造执行',()=>fixture(async({page,writes})=>{
 await page.goto(profile.url+'/manage/builder');await page.getByLabel('Agent 名称',{exact:true}).fill('键盘搭建');await page.getByLabel('Agent ID',{exact:true}).fill('keyboard-build');await page.getByLabel('所属部门',{exact:true}).fill('研发');const step=page.getByRole('button',{name:/2\s*人设与模型/});await step.focus();await page.keyboard.press('Enter');await page.getByRole('heading',{name:'人设与模型',exact:true}).waitFor();await page.getByLabel('系统提示词',{exact:true}).fill('键盘输入的人设');await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByRole('heading',{name:/^能力配置/}).waitFor();await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByRole('heading',{name:'发布范围',exact:true}).waitFor();await page.getByLabel('指定用户白名单',{exact:true}).fill('human:alice');await page.getByRole('button',{name:/2\s*人设与模型/}).click();assert.equal(await page.getByLabel('系统提示词',{exact:true}).inputValue(),'键盘输入的人设');assert.equal(writes.length,0);await page.setViewportSize({width:390,height:844});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await picture(page,'a-builder-keyboard-390');
}));
test('Builder拒绝后不启用保存，USER字段不可写且预览不冒充已存',()=>fixture(async({page,writes})=>{
 await page.goto(profile.url+'/manage/builder');await page.getByRole('heading',{name:'当前身份未取得读取权限',exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'下一步',exact:true}).isDisabled(),true);assert.equal(await page.getByRole('link',{name:'调试此已保存草稿',exact:true}).count(),0);await page.getByText('尚未取得可编辑配置。',{exact:false}).waitFor();assert.equal(writes.length,0);await picture(page,'a-builder-denied-1280');
},{status:403,role:'USER'}));
