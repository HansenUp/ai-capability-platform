import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;const id='preflight-ui-'+Date.now();
const headers={'X-Console-User':'ops','X-Console-Role':'TENANT_ADMIN','X-Console-Tenant':'default'};
before(async()=>{engine=await browser();const r=await fetch(profile.url+'/console/agents',{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify({agent_id:id,version:'1',system_prompt:'只读预检',harness:'mock',config:{core_tool_limit:7,extension:{retained:true}}})});assert.equal(r.status,201);});after(async()=>engine?.close());
async function scenario(fn){const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6000);try{await fn(page);}finally{await context.close();}}
test('Agent列表选择版本只读预检，不发布、不调用模型、不写配置',()=>scenario(async page=>{
 const writes=[];page.on('request',r=>{if(r.method()==='POST'&&new URL(r.url()).pathname.startsWith('/console/'))writes.push(new URL(r.url()).pathname);});await page.goto(profile.url+'/manage/agents');await page.getByLabel('搜索名称或编号',{exact:true}).fill(id);await page.getByRole('checkbox',{name:'选择版本 '+id+'@1',exact:true}).check();await page.getByRole('button',{name:'只读预检所选版本',exact:true}).click();await page.getByRole('status').filter({hasText:'只读预检完成'}).waitFor();const panel=page.getByRole('region',{name:'草稿与批量只读预检',exact:true});assert.match(await panel.innerText(),/工具上限 7/);assert.match(await panel.innerText(),/本预检不执行草稿/);assert.match(await panel.innerText(),/隔离草稿仅支持受限Mock/);assert.deepEqual(writes,['/console/agents/preflight']);const rows=await(await page.request.get(profile.url+'/console/agents',{headers})).json();assert.deepEqual(rows.find(r=>r.agent_id===id).config,{core_tool_limit:7,extension:{retained:true}});assert.equal(rows.find(r=>r.agent_id===id).status,'draft');
}));
test('版本调试准备正确定位，错误读取不保留上次结果',()=>scenario(async page=>{
 await page.goto(profile.url+'/manage/debug-preflight?agent='+id+'&version=1');await page.getByRole('button',{name:'只读预检所选版本',exact:true}).click();await page.getByRole('status').filter({hasText:'只读预检完成'}).waitFor();await page.route('**/console/agents/preflight',r=>r.fulfill({status:403,json:{detail:'denied'}}));await page.getByRole('button',{name:'只读预检所选版本',exact:true}).click();await page.getByRole('alert').waitFor();assert.equal(await page.getByRole('status').filter({hasText:'只读预检完成'}).count(),0);assert.equal(await page.getByText('工具上限 7',{exact:false}).count(),0);
}));
