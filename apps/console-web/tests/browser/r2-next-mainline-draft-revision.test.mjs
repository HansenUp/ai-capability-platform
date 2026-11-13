/** Actual Console draft persistence, two independent editor tabs; no HTTP mocks. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const button=(p,name)=>p.getByRole('button',{name,exact:true});
async function finish(p){for(let i=0;i<3;i++)await button(p,'下一步').click();await button(p,'保存草稿').click();}
test('真实双页草稿：旧编辑不能覆盖，新读取后可继续保存',async()=>{
 const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));
 const a=await context.newPage(),b=await context.newPage();a.setDefaultTimeout(10000);b.setDefaultTimeout(10000);
 const id='cas-ui-'+Date.now();
 try{
 await a.goto(profile.url+'/manage/builder');await a.getByLabel('Agent 名称',{exact:true}).fill(id);await a.getByLabel('Agent ID',{exact:true}).fill(id);await a.getByLabel('所属部门',{exact:true}).fill('合成验收');await button(a,'下一步').click();await a.getByLabel('系统提示词',{exact:true}).fill('合成测试');await button(a,'下一步').click();await button(a,'下一步').click();await button(a,'保存草稿').click();await a.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
 const url=profile.url+'/manage/builder?agent='+id+'&version=1';await a.goto(url);await b.goto(url);await a.getByLabel('Agent 名称',{exact:true}).fill('先保存');await b.getByLabel('Agent 名称',{exact:true}).fill('旧页编辑保留');await finish(a);await a.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();await finish(b);await b.getByText(/草稿版本冲突，未覆盖服务端/).waitFor();await b.getByRole('button',{name:/1\s*基础信息/}).click();assert.equal(await b.getByLabel('Agent 名称',{exact:true}).inputValue(),'旧页编辑保留');
 b.once('dialog',d=>d.accept());await button(b,'放弃改动并重新读取').click();await b.waitForFunction(()=>document.querySelector('input[placeholder="例如：客户服务助理"]')?.value==='先保存');await b.getByLabel('Agent 名称',{exact:true}).fill('核对后保存');await finish(b);await b.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();await a.reload();await a.waitForFunction(()=>document.querySelector('input[placeholder="例如：客户服务助理"]')?.value==='核对后保存');
 }finally{await context.close();}
});
