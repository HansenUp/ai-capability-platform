/** HTTP page contracts; current identity/authorization remains authoritative on the server. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const audit={id:71,tenant:'default',ts:'2026-11-07T00:00:00Z',actor:'alice',action:'agent.update',object:'SYNTHETIC-AGENT@1',detail:{before:{status:'draft'},after:{status:'draft',config_digest:'a'.repeat(64)}}};
const tenant={tenant_id:'default',display_name:'SYNTHETIC-TENANT',description:'synthetic',max_agents:10,current_agents:2,console_role:'TENANT_ADMIN'};
const button=(p,name)=>p.getByRole('button',{name,exact:true});
async function fixture(fn,{role='TENANT_ADMIN'}={}){
 const context=await engine.newContext();await context.addInitScript(role=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',tenant:'default',role})),role);
 const page=await context.newPage();page.setDefaultTimeout(7000);const calls=[],writes=[];let denied=false,lost=false,current={...tenant};
 await page.route('**/console/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname.replace('/console','');calls.push(path);if(request.method()!=='GET')writes.push({path,body:request.postDataJSON()});
  if(denied)return route.fulfill({status:403,json:{detail:'private failure'}});
  if(path==='/audit/search')return route.fulfill({json:{items:[audit],next_before_id:null}});
  if(path==='/audit/71')return route.fulfill({json:audit});
  if(path==='/tenant-governance'){
   if(request.method()==='PUT'){current={...current,...request.postDataJSON()};if(lost)return route.abort();}
   return route.fulfill({json:current});
  }
  if(path==='/directory/users')return route.fulfill({json:{items:[{id:1,subject:'alice',display_name:'SYNTHETIC-USER',issuer:'synthetic'}]}});
  if(path==='/tenant-governance/groups')return route.fulfill({json:{items:[{key:'synthetic',display_name:'SYNTHETIC-GROUP',description:'',member_ids:[1]}]}});
  if(path==='/agents')return route.fulfill({json:[{agent_id:'synthetic-agent'}]});
  if(path==='/agents/synthetic-agent/admins')return route.fulfill({json:{agent_id:'synthetic-agent',users:['alice']}});
  return route.fulfill({status:404});
 });
 try{await fn({page,calls,writes,deny:()=>denied=true,lose:()=>lost=true});}finally{await context.close();}
}
async function picture(page,name){if(!process.env.R2_CONSOLE_EXIT_SHOTS)return;await mkdir(process.env.R2_CONSOLE_EXIT_SHOTS,{recursive:true});await page.screenshot({path:join(process.env.R2_CONSOLE_EXIT_SHOTS,name+'.png'),fullPage:true});}
async function query(page){await page.goto(profile.url+'/manage/audit');await button(page,'查询审计记录').click();await button(page,'查看审计详情 #71').waitFor();}
test('审计详情读回后移焦点，Escape关闭并返回触发按钮，纯只读',()=>fixture(async({page,writes})=>{
 await query(page);const trigger=button(page,'查看审计详情 #71');await trigger.click();const region=page.getByRole('region',{name:'审计详情与前后值',exact:true});await region.waitFor();await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='审计详情与前后值');
 await picture(page,'audit-detail-keyboard-1440');await page.keyboard.press('Escape');assert.equal(await region.count(),0);assert.equal(await trigger.evaluate(el=>el===document.activeElement),true);assert.equal(writes.length,0);
}));
test('审计详情显式关闭可回到来源，筛选变化清详情及导出',()=>fixture(async({page,writes})=>{
 await query(page);const trigger=button(page,'查看审计详情 #71');await trigger.click();await button(page,'关闭审计详情').click();assert.equal(await trigger.evaluate(el=>el===document.activeElement),true);await trigger.click();await page.getByLabel('对象',{exact:true}).fill('different-agent');assert.equal(await page.getByRole('region',{name:'审计详情与前后值',exact:true}).count(),0);assert.equal(await button(page,'导出当前页审计').isDisabled(),true);assert.equal(writes.length,0);
}));
test('审计导出前撤权不下载旧页且清旧详情',()=>fixture(async({page,writes,deny})=>{
 await query(page);await button(page,'查看审计详情 #71').click();await button(page,'关闭审计详情').waitFor();let downloads=0;page.on('download',()=>downloads++);deny();await button(page,'导出当前页审计').click();await page.getByRole('alert').filter({hasText:'权限已变化'}).waitFor();assert.equal(downloads,0);assert.equal(await page.getByText('SYNTHETIC-AGENT@1',{exact:true}).count(),0);assert.equal(await button(page,'导出当前页审计').isDisabled(),true);assert.equal(writes.length,0);
}));
test('普通USER无法读取审计或治理，页面不发管理请求',()=>fixture(async({page,calls,writes})=>{
 for(const path of ['/manage/audit','/manage/tenant']){await page.goto(profile.url+path);await page.getByRole('alert').filter({hasText:/需要/}).first().waitFor();}assert.equal(calls.length,0);assert.equal(writes.length,0);await picture(page,'governance-user-denied-1440');
},{role:'USER'}));
test('治理丢响应后刷新不解锁，精确核对与显式结束不重投',()=>fixture(async({page,writes,lose})=>{
 await page.goto(profile.url+'/manage/tenant');await page.getByRole('status').filter({hasText:'已读取当前租户'}).waitFor();lose();await page.getByLabel('租户名称',{exact:true}).fill('changed-synthetic');await button(page,'保存租户与配额').click();await page.getByRole('heading',{name:'治理变更结果尚未确认',exact:true}).waitFor();await button(page,'只读刷新治理状态').click();await page.getByRole('status').filter({hasText:'已读取当前租户'}).waitFor();assert.equal(await button(page,'保存租户与配额').isDisabled(),true);await button(page,'只读核对原治理变更').click();await button(page,'已核对当前状态，结束本次治理等待').click();assert.equal(writes.length,1);assert.equal(await button(page,'保存租户与配额').isDisabled(),true);
}));
test('390px审计/治理表为可命名键盘区域，主体无横向溢出',()=>fixture(async({page,writes})=>{
 await page.setViewportSize({width:390,height:900});for(const name of ['audit','tenant']){if(name==='audit')await query(page);else {await page.goto(profile.url+'/manage/tenant');await page.getByRole('status').filter({hasText:'已读取当前租户'}).waitFor();}
 const region=page.getByRole('region',{name:name==='audit'?'审计记录表，可横向滚动':'治理分组表，可横向滚动',exact:true});await region.focus();assert.equal(await region.evaluate(el=>el===document.activeElement),true);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);await picture(page,name+'-exit-390');}assert.equal(writes.length,0);
}));
