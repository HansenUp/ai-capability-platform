import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const surfaces=[
 ['agents','/manage/agents','Agent 列表'],['builder','/manage/builder','零代码搭建'],
 ['debug','/manage/draft-debug','草稿调试台'],['release','/manage/releases','发布与灰度'],
 ['runs','/manage/runs','Run 运行记录'],['approval','/manage/approvals','审批中心'],
 ['audit','/manage/audit','操作审计'],['tenant','/manage/tenant','租户与成员'],
];
for(const [name,path,heading] of surfaces)test('H模块拒绝/未核验态可达与双宽度布局 '+name,async()=>{
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6500);
 await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'readonly-person',role:'USER',tenant:'visible-test'})));
 await page.route('**/console/**',route=>route.fulfill({status:403,json:{detail:'PRIVATE_DENIED_PAYLOAD_H'}}));
 try{
  await page.goto(profile.url+path);await page.getByRole('heading',{name:heading,exact:true}).waitFor();
  for(const width of [1440,390]){
   await page.setViewportSize({width,height:1000});
   const size=await page.evaluate(()=>({scroll:document.documentElement.scrollWidth,client:document.documentElement.clientWidth}));
   assert.ok(size.scroll<=size.client+1,JSON.stringify({name,width,...size}));
   const skip=page.getByRole('link',{name:'跳到主内容',exact:true});await skip.evaluate(el=>el.focus());await skip.press('Enter');
   assert.equal(await page.locator('#console-main').evaluate(el=>el===document.activeElement),true);
   assert.equal(await page.getByText('PRIVATE_DENIED_PAYLOAD_H',{exact:false}).count(),0);
   if(process.env.CONSOLE_CLOSEOUT_SHOTS)await page.screenshot({path:process.env.CONSOLE_CLOSEOUT_SHOTS+'/h-'+name+'-'+width+'.png',fullPage:true});
  }
 }finally{await context.close();}
});
const run={run_id:'run_h_unknown',agent_id:'demo',agent_version:'1',subject:'human:alice',state:'working',last_seq:1,created_at:'2026-11-06T00:00:00Z'};
const diagnostic={run_id:run.run_id,last_seq:1,state:'working',mode:'async',elapsed_ms:null,tokens:null,cost:null,state_path:['submitted','working'],checkpoints:[{seq:1,type:'run.created',ts:run.created_at,restorable:true,restore_policy:'latest_log_replay_only'}],event_scan_complete:true,lease_epoch:1,fault_drill:{status:'not_executed_by_this_read',takeover_evidence:false,kill_within_60s_verified:false}};
test('H同身份重新应用不能抹掉原Run未知恢复写锁',async()=>{
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6500);let posts=0;
 await page.route('**/v1/**',async route=>{const req=route.request(),path=new URL(req.url()).pathname;
  if(path.endsWith('/restore-checkpoint')){posts++;return route.abort('failed');}
  if(path.endsWith('/inspector'))return route.fulfill({json:diagnostic});
  if(path.endsWith('/events'))return route.fulfill({json:[{run_id:run.run_id,seq:1,type:'run.created',ts:run.created_at,payload:{agent_id:'demo'}}]});
  if(path==='/v1/runs/'+run.run_id)return route.fulfill({json:run});
  return route.fulfill({status:404,json:{detail:'not found'}});
 });
 async function apply(){await page.getByLabel('访问令牌',{exact:true}).fill('same-synthetic-user-token');await page.getByRole('button',{name:'应用读取身份并清空旧数据',exact:true}).click();}
 async function read(){await page.getByLabel('Run ID',{exact:true}).fill(run.run_id);await page.getByRole('button',{name:'读取指定 Run',exact:true}).click();await page.getByRole('button',{name:'读取检查点与运行诊断',exact:true}).click();}
 try{
  await page.goto(profile.url+'/manage/runs');await apply();await read();
  await page.getByRole('button',{name:'从此检查点恢复',exact:true}).click();await page.getByRole('button',{name:'确认恢复当前检查点一次',exact:true}).click();await page.getByRole('region',{name:'检查点恢复结果待核对',exact:true}).waitFor();await page.getByRole('alert').waitFor();
  await apply();await read();assert.equal(await page.getByRole('button',{name:'从此检查点恢复',exact:true}).isDisabled(),true);assert.equal(posts,1);
 }finally{await context.close();}
});

test('H键盘跳到主内容不重建Run页或抹掉读取身份',async()=>{
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6500);
 try{
  await page.goto(profile.url+'/manage/runs');
  await page.getByLabel('访问令牌',{exact:true}).fill('synthetic-preserved-user');
  await page.getByRole('button',{name:'应用读取身份并清空旧数据',exact:true}).click();
  await page.getByLabel('Run ID',{exact:true}).fill('run_h_preserved');
  const skip=page.getByRole('link',{name:'跳到主内容',exact:true});await skip.evaluate(el=>el.focus());await skip.press('Enter');
  assert.equal(await page.locator('#console-main').evaluate(el=>el===document.activeElement),true);
  assert.equal(await page.getByLabel('Run ID',{exact:true}).inputValue(),'run_h_preserved');
  assert.equal(await page.getByLabel('Run ID',{exact:true}).isEnabled(),true);
 }finally{await context.close();}
});

test('H跳到主内容不清空未保存搭建草稿或发送保存',async()=>{
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6500);let writes=0;
 await page.route('**/console/**',route=>{const req=route.request();if(req.method()!=='GET'){writes++;return route.fulfill({status:500});}if(new URL(req.url()).pathname==='/console/agents')return route.fulfill({json:[]});return route.fulfill({status:404});});
 try{
  await page.goto(profile.url+'/manage/builder');await page.getByLabel('Agent 名称',{exact:true}).fill('H未保存草稿');
  const skip=page.getByRole('link',{name:'跳到主内容',exact:true});await skip.evaluate(el=>el.focus());await skip.press('Enter');
  assert.equal(await page.locator('#console-main').evaluate(el=>el===document.activeElement),true);
  assert.equal(await page.getByLabel('Agent 名称',{exact:true}).inputValue(),'H未保存草稿');assert.equal(writes,0);
 }finally{await context.close();}
});
