/** Public engineering smoke; mock execution is not model semantic qualification. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {browser,profile} from './support.mjs';
test('表单显式无业务工具→保存→同对象一次mock Runtime调试与ACK',{timeout:180000,skip:process.env.CORE_FORM_SMOKE!=='1'},async t=>{
 const dir=process.env.H8_BUILDER_EVIDENCE;await mkdir(dir,{recursive:true});
 const engine=await browser(),context=await engine.newContext({viewport:{width:1440,height:960}});t.after(async()=>{await context.close();await engine.close();});
 const tokens=JSON.parse(await readFile(profile.tokens,'utf8'));
 await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'ADMIN',tenant:'default'})));
 const page=await context.newPage();page.setDefaultTimeout(30000);
 const agent='form-smoke-'+Date.now(),receipts=[],writes=[];let sid='',error='';
 const record=async()=>writeFile(join(dir,'live.json'),JSON.stringify({agent,sid,scope:'Public engineering mock Runtime smoke; not NL or local-model semantic acceptance',receipts,writes,error},null,2)+'\n');
 page.on('request',r=>{if(!['GET','HEAD'].includes(r.method()))writes.push({method:r.method(),path:new URL(r.url()).pathname});});
 const button=name=>page.getByRole('button',{name,exact:true});
 const token=()=>page.getByLabel('本次会话调试用户令牌',{exact:true}).fill(tokens.alice);
 const confirm=async()=>{await button('确认本次会话调试操作').click();await page.getByRole('alertdialog',{name:'会话草稿调试操作确认',exact:true}).waitFor({state:'hidden'});};
 const response=async(promise,kind)=>{const r=await promise;const item={kind,status:r.status(),body:await r.json()};receipts.push(item);await record();assert.ok(r.ok(),kind+' HTTP '+r.status());return item.body;};
 try{
  await page.goto(profile.url+'/manage/builder');
  for(const [name,value] of Object.entries({'Agent ID':agent,'版本':'1','Agent 名称':'公开工程无工具烟测','所属部门':'本地合成','Owner':'alice'}))await page.getByLabel(name,{exact:true}).fill(value);
  await button('下一步').click();await page.getByLabel('系统提示词',{exact:true}).fill('这是公开工程mock回显烟测；不验证模型语义。');
  await page.getByText('高级配置（保留扩展字段）',{exact:true}).click();
  assert.deepEqual(JSON.parse(await page.getByLabel('原始扩展配置 JSON',{exact:true}).inputValue()).tools,[]);
  await page.getByRole('checkbox',{name:'保存展示与发布范围信息',exact:true}).uncheck();
  await button('下一步').click();assert.equal(await page.getByLabel('工具使用方式',{exact:true}).inputValue(),'none');
  await button('下一步').click();
  const save=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/console/agents');
  await button('保存草稿').click();const saved=await response(save,'form-save');assert.deepEqual(saved.config.tools,[]);assert.equal(saved.harness,'mock');
  await page.goto(profile.url+'/manage/builder-assistant?agent='+agent+'&version=1');
  const creation=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/console/builder/sessions');
  await button('创建搭建会话').click();await response(creation,'create-debug-session');await page.waitForURL(u=>!!u.searchParams.get('session'));sid=new URL(page.url()).searchParams.get('session');await record();
  await token();await button('核对会话草稿与本人调试账本').click();await page.getByText('已核对当前已保存草稿与本人账本，尚未登记或执行。',{exact:true}).waitFor();
  await page.getByLabel('本次会话调试输入',{exact:true}).fill('公开合成工程回显烟测');
  await page.getByRole('checkbox',{name:'确认使用公开合成输入并按当前草稿真实隔离执行',exact:true}).check();
  await token();const prepare=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname.endsWith('/debug/attempts'));
  await button('登记本次会话草稿调试').click();await confirm();await response(prepare,'prepare');await page.getByRole('heading',{name:'已登记，尚未执行',exact:true}).waitFor();
  await token();const execute=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname.endsWith('/execute'));
  await writeFile(join(dir,'execute-once.json'),JSON.stringify({agent,sid,at:new Date().toISOString()}),{flag:'wx'});
  await button('执行此已登记调试一次').click();await confirm();const result=await response(execute,'execute');assert.ok(result.result.run_id);assert.equal(result.result.run_state,'completed');
  await token();const ack=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname.endsWith('/acknowledge'));
  await button('本人确认本次会话调试回执').click();await confirm();await response(ack,'ack');
  assert.equal(writes.filter(w=>w.path.endsWith('/execute')).length,1);assert.equal(writes.some(w=>w.path.endsWith('/conversation')),false);
  await page.screenshot({path:join(dir,'saved-debug-1440.png')});
 }catch(e){error=String(e);await page.screenshot({path:join(dir,'first-failure.png')});throw e;}finally{await record();}
});
