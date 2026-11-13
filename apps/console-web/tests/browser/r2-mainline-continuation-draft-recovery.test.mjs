/** Real Console UI saves; only the response delivery is fault-injected after route.fetch commits. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const button=(page,name)=>page.getByRole('button',{name,exact:true});
async function context(){const value=await engine.newContext();await value.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));return value;}
async function loseFirstSave(page){const writes=[];await page.route('**/console/agents',async route=>{
 if(route.request().method()!=='POST')return route.continue();
 writes.push(route.request().postDataJSON());
 if(writes.length!==1)return route.continue();
 const saved=await route.fetch();assert.equal(saved.status(),201,await saved.text());await route.abort('failed');
});return writes;}
async function createBuilder(page,id){await page.goto(profile.url+'/manage/builder');await page.getByLabel('Agent 名称',{exact:true}).fill(id);await page.getByLabel('Agent ID',{exact:true}).fill(id);await page.getByLabel('所属部门',{exact:true}).fill('本地合成');await button(page,'下一步').click();await page.getByLabel('系统提示词',{exact:true}).fill('恢复链合成人设');await button(page,'下一步').click();await button(page,'下一步').click();await button(page,'保存草稿').click();}
test('真实Builder：已提交但响应丢失→精确核对/显式收口→后续编辑保留并以新revision保存',async()=>{
 const owned=await context(),page=await owned.newPage();page.setDefaultTimeout(10000);const id='recovery-builder-'+Date.now();
 try{
  const writes=await loseFirstSave(page);await createBuilder(page,id);await button(page,'只读核对保存状态').waitFor();assert.equal(writes.length,1);
  await page.getByRole('button',{name:/1\s*基础信息/}).click();await page.getByLabel('Agent 名称',{exact:true}).fill('响应丢失后的未保存编辑');
  await button(page,'只读核对保存状态').click();await button(page,'确认采用已核对草稿并继续编辑').click();
  await page.getByRole('status').filter({hasText:'后续编辑仍未保存'}).waitFor();assert.equal(await page.getByLabel('Agent 名称',{exact:true}).inputValue(),'响应丢失后的未保存编辑');assert.equal(await page.getByText('有未保存改动',{exact:true}).count(),1);assert.equal(writes.length,1);
  for(let i=0;i<3;i++)await button(page,'下一步').click();await button(page,'保存草稿').click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
  assert.equal(writes.length,2);assert.equal(writes[0].expected_revision,0);assert.equal(writes[1].expected_revision,1);assert.equal(writes[1].config.presentation.name,'响应丢失后的未保存编辑');
  await page.reload();await page.goto(profile.url+'/manage/builder?agent='+id+'&version=1');await page.waitForFunction(()=>document.querySelector('input[placeholder="例如：客户服务助理"]')?.value==='响应丢失后的未保存编辑');
 }finally{await owned.close();}
});
test('真实高级草稿：丢响应核对ACK采用revision，下一保存无冲突且原请求不重投',async()=>{
 const owned=await context(),page=await owned.newPage();page.setDefaultTimeout(10000);const id='recovery-advanced-'+Date.now();
 try{
  const writes=await loseFirstSave(page);await page.goto(profile.url+'/manage/advanced-agent');await page.getByLabel('Agent ID',{exact:true}).fill(id);await page.getByLabel('系统提示词',{exact:true}).fill('首次草稿');await button(page,'仅保存草稿').click();
  await page.getByRole('region',{name:'写结果只读核对',exact:true}).waitFor();await button(page,'只读核对此次变更').click();await button(page,'已核对当前状态，结束本次操作').click();
  await page.getByRole('status').filter({hasText:'已采用核对后的草稿版本基线'}).waitFor();assert.equal(writes.length,1);
  await page.getByLabel('系统提示词',{exact:true}).fill('核对后继续编辑');await button(page,'仅保存草稿').click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
  assert.equal(writes.length,2);assert.equal(writes[0].expected_revision,0);assert.equal(writes[1].expected_revision,1);assert.equal(writes[1].system_prompt,'核对后继续编辑');
 }finally{await owned.close();}
});

test('草稿核对撤权：保留编辑与写锁，不显示可确认恢复且不重投（HTTP契约）',async()=>{
 const owned=await context(),page=await owned.newPage();page.setDefaultTimeout(7000);let writes=0,revoked=false;
 await page.route('**/console/agents',route=>{if(route.request().method()==='POST'){writes++;revoked=true;return route.abort();}return revoked?route.fulfill({status:403,json:{detail:'revoked'}}):route.fulfill({json:[]});});
 try{await createBuilder(page,'denied-recovery');await button(page,'只读核对保存状态').click();await page.getByRole('alert').filter({hasText:'继续保留编辑及写入锁'}).waitFor();assert.equal(await button(page,'确认采用已核对草稿并继续编辑').count(),0);assert.equal(await button(page,'保存草稿').isDisabled(),true);assert.equal(writes,1);}finally{await owned.close();}
});
