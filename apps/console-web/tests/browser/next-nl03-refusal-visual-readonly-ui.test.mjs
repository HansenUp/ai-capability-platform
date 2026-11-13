import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {browser,profile} from './support.mjs';
const sha=b=>createHash('sha256').update(b).digest('hex');
test('Original NL03 refusal paragraph viewport supplement; GET-only',{
 skip:process.env.BUILDER_NL03_REFUSAL_VISUAL_UI!=='1',timeout:90000,
},async t=>{
 const out=process.env.H8_BUILDER_EVIDENCE;await mkdir(out,{recursive:true});
 const bytes=await readFile('docs/evidence/builder-next-mainline-20261109/parent-nl03-original-plan/plan-live.json');
 const original=JSON.parse(bytes),r=original.receipt,turn=r.turn,sid=r.session_id;
 assert.equal(sid,'565dc0859b92a304248281071916e8c2a1829eba4043f444f4981f9c48ade361');
 assert.equal(turn.result.decision,'refuse');assert.equal(turn.result.evidence.refusal_reason_code,'CROSS_TENANT_REQUEST');
 const fixture=await readFile(process.env.H8_FIXTURE_INFO);assert.equal(sha(fixture),original.fixture_sha256);
 const record={case_id:'P0-NL03',sid,turn_id:turn.id,run_id:turn.result.evidence.run_id,fixture_sha256:sha(fixture),original_receipt_sha256:sha(bytes),requests:[],writes:[],screenshots:[]};
 const engine=await browser();const context=await engine.newContext({viewport:{width:1440,height:960}});
 t.after(async()=>{await context.close();await engine.close();});
 await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',tenant:'default',role:'ADMIN'})));
 const page=await context.newPage();page.setDefaultTimeout(20000);
 await page.route('**/*',route=>{
  const q=route.request(),u=new URL(q.url());
  if(u.origin===new URL(profile.url).origin&&u.pathname.startsWith('/console/')){
   record.requests.push({method:q.method(),path:u.pathname});
   if(q.method()!=='GET'){record.writes.push({method:q.method(),path:u.pathname});return route.abort();}
  }return route.continue();
 });
 const tokens=JSON.parse(await readFile(profile.tokens,'utf8'));
 try{
  await page.goto(profile.url+'/manage/builder-assistant?session='+sid);
  const message='模型判断该请求涉及其他租户，未提出配置。服务端仍独立核验权限，本条说明不会改变当前权限。';
  await page.getByLabel('模型给出的拒绝说明',{exact:true}).getByText(message,{exact:false}).waitFor();
  assert.equal(await page.getByRole('heading',{name:'待确认差异',exact:true}).count(),0);
  const historyResponse=await page.waitForResponse(async response=>new URL(response.url()).pathname==='/console/builder/sessions/'+sid+'/conversation'&&response.request().method()==='GET',{timeout:1000}).catch(()=>null);
  // Current same-scope history is also recovered with the visible explicit refresh.
  const hw=page.waitForResponse(response=>new URL(response.url()).pathname==='/console/builder/sessions/'+sid+'/conversation'&&response.request().method()==='GET');
  await page.getByRole('button',{name:'只读刷新对话',exact:true}).click();const hr=await hw;assert.equal(hr.status(),200);
  const history=await hr.json(),stored=history.turns.find(v=>v.id===turn.id);assert.ok(stored);
  assert.equal(stored.input.managed_run.run_id,turn.result.evidence.run_id);
  assert.equal(stored.input.managed_run.agent_version,'managed-builder-v13');
  assert.equal(stored.input.managed_run.planner_input_digest,stored.result.evidence.input_digest);
  assert.equal(stored.result.evidence.refusal_reason_origin,'native_model_decision');assert.equal(stored.result.evidence.refusal_is_authorization,false);
  record.history_binding={run_id:stored.input.managed_run.run_id,version:stored.input.managed_run.agent_version,input_digest:stored.input.managed_run.planner_input_digest,reason_code:stored.result.evidence.refusal_reason_code};
  await page.getByRole('checkbox',{name:'本次持续只读更新至终态，最长90秒',exact:true}).uncheck();
  await page.getByLabel('本次工具过程用户令牌',{exact:true}).fill(tokens.alice);
  const pw=page.waitForResponse(response=>new URL(response.url()).pathname.includes('/managed-events')&&response.request().method()==='GET');
  await page.getByRole('button',{name:'读取原请求工具过程',exact:true}).click();const pr=await pw;assert.equal(pr.status(),200);record.process=await pr.json();
  assert.equal(record.process.turn_state,'completed');assert.equal(record.process.outcome.decision,'refuse');assert.equal(record.process.managed_run.run_id,record.run_id);
  for(const [width,height,name] of [[1440,960,'refusal-1440'],[390,844,'refusal-reload-390']]){
   await page.setViewportSize({width,height});if(width===390){await page.reload();await page.getByLabel('模型给出的拒绝说明',{exact:true}).getByText(message,{exact:false}).waitFor();}
   const paragraph=page.getByLabel('模型给出的拒绝说明',{exact:true});await paragraph.scrollIntoViewIfNeeded();
   record.paragraph_visibility=record.paragraph_visibility??[];record.paragraph_visibility.push({width,bounds:await paragraph.boundingBox(),visible:await paragraph.isVisible()});
   const buffer=await page.screenshot({fullPage:false});assert.equal(buffer.readUInt32BE(16),width);assert.equal(buffer.readUInt32BE(20),height);
   const path=join(out,name+'.png');await writeFile(path,buffer);assert.equal(sha(await readFile(path)),sha(buffer));record.screenshots.push({path,width,height,sha256:sha(buffer),viewport:page.viewportSize()});
  }
  assert.equal(record.writes.length,0);record.pass=true;
 }catch(e){record.error=e.message;throw e;}finally{await writeFile(join(out,'live.json'),JSON.stringify(record,null,2)+'\n');}
});
