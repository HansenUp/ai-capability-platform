import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;
before(async()=>{engine=await browser();});after(async()=>engine?.close());
test('故障演练：核验、明确确认、单次启动、手动恢复与内存令牌',async()=>{
 const context=await engine.newContext(),page=await context.newPage();let writes=0;const id='00000000-0000-4000-8000-000000000001';let row;
 await page.route('**/console/recovery-drills**',async route=>{const request=route.request();assert.equal(request.headers().authorization,'Bearer memory-only');if(request.method()==='POST'){writes++;const body=request.postDataJSON();assert.deepEqual(Object.keys(body).sort(),['confirm','drill_id']);assert.equal(body.confirm,true);row={drill_id:body.drill_id,status:'RUNNING',owner:'ops',created_at:'2026-11-05',result:null};return route.fulfill({status:202,json:row});}if(request.url().endsWith('/identity'))return route.fulfill({json:{user:'ops',runtime_platform_admin:true}});return route.fulfill({json:{items:[{...row,drill_id:row?.drill_id??id,status:'COMPLETED',result:{recovery_seconds:3.262,lease_before:['owner',1,1],final:['completed',2,3],tool_attempts:1,tool_effects:1}}]}});});
 try{await page.goto(profile.url+'/manage/recovery');await page.getByLabel('终端用户访问令牌',{exact:true}).fill('memory-only');await page.getByRole('button',{name:'验证演练权限',exact:true}).click();await page.getByText('身份与管理员权限验证通过',{exact:true}).waitFor();await page.getByRole('checkbox').check();await page.getByRole('button',{name:'确认启动一次',exact:true}).click();await page.getByRole('status').filter({hasText:'已提交一次'}).waitFor();assert.equal(writes,1);assert.equal(await page.getByRole('button',{name:'确认启动一次',exact:true}).isDisabled(),true);await page.getByRole('button',{name:'手动读取本人历史',exact:true}).click();await page.getByText('3.262 秒',{exact:true}).waitFor();assert.equal(await page.evaluate(()=>JSON.stringify(localStorage).includes('memory-only')||JSON.stringify(sessionStorage).includes('memory-only')),false);}finally{await context.close();}
});

test('故障演练：启动结果未知时不自动重投',async()=>{
 const context=await engine.newContext(),page=await context.newPage();let writes=0;
 await page.route('**/console/recovery-drills**',async route=>{const req=route.request();if(req.method()==='POST'){writes++;return route.fulfill({status:502,json:{detail:'unknown'}});}return route.fulfill({json:req.url().endsWith('/identity')?{runtime_platform_admin:true}:{items:[]}});});
 try{await page.goto(profile.url+'/manage/recovery');await page.getByLabel('终端用户访问令牌',{exact:true}).fill('memory-only');await page.getByRole('button',{name:'验证演练权限',exact:true}).click();await page.getByText('身份与管理员权限验证通过',{exact:true}).waitFor();await page.getByRole('checkbox').check();await page.getByRole('button',{name:'确认启动一次',exact:true}).click();await page.getByRole('status').filter({hasText:'未自动重试'}).waitFor();assert.equal(writes,1);assert.equal(await page.getByRole('button',{name:'确认启动一次',exact:true}).isDisabled(),true);await page.getByRole('button',{name:'手动读取本人历史',exact:true}).click();assert.equal(writes,1);}finally{await context.close();}
});
