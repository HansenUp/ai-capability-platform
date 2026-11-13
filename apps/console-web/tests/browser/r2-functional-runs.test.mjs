/** HTTP-mocked page contracts; these do not represent actual end-to-end business runs. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;
before(async()=>{engine=await browser();});after(async()=>engine?.close());
const button=(p,name)=>p.getByRole('button',{name,exact:true});
async function scenario(action){const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6000);let requests=0;await page.route('**/v1/runs**',async route=>{requests++;const path=new URL(route.request().url()).pathname;if(path.endsWith('/events'))return route.fulfill({json:[]});if(path==='/v1/runs/run_contract')return route.fulfill({json:{run_id:'run_contract',agent_id:'a',agent_version:'1',state:'auth-required',subject:'human:alice',last_seq:0,mode:'chat',elapsed_ms:null}});return route.fulfill({json:{items:[],next_cursor:null}});});try{await page.goto(profile.url+'/manage/runs');await page.getByLabel('访问令牌',{exact:true}).fill('synthetic-contract-token');await button(page,'应用读取身份并清空旧数据').click();await action(page,()=>requests);}finally{await context.close();}}
async function inspect(page){await page.getByLabel('Run ID',{exact:true}).fill('run_contract');await button(page,'读取指定 Run').click();await page.getByRole('heading',{name:'run_contract · auth-required',exact:true}).waitFor();}
test('Run身份输入变化即清旧详情并阻断旧授权读写',()=>scenario(async(page,count)=>{await inspect(page);const before=count();await page.getByLabel('访问令牌',{exact:true}).fill('other-contract-token');assert.equal(await page.getByRole('region',{name:'运行详情',exact:true}).count(),0);assert.equal(await button(page,'刷新 Run 列表').isDisabled(),true);assert.equal(await button(page,'只读恢复本人定时记录').isDisabled(),true);assert.match(await page.getByRole('status').innerText(),/身份输入已变化/);assert.equal(count(),before);}));
test('修改Run定位清旧详情和后续操作，显式读取后才恢复',()=>scenario(async page=>{await inspect(page);await page.getByLabel('Run ID',{exact:true}).fill('run_other');assert.equal(await page.getByRole('region',{name:'运行详情',exact:true}).count(),0);assert.equal(await page.getByRole('link',{name:'处理此Run审批',exact:true}).count(),0);await inspect(page);assert.equal(await page.getByRole('link',{name:'处理此Run审批',exact:true}).getAttribute('href'),'/manage/approvals?run=run_contract');}));
test('待审批Run提供同对象明确衔接，无后台写请求',()=>scenario(async page=>{let writes=0;page.on('request',r=>{if(r.method()==='POST')writes++;});await inspect(page);const actions=page.getByRole('region',{name:'当前Run后续操作',exact:true});assert.match(await actions.innerText(),/等待审批/);assert.equal(await actions.getByRole('link',{name:'在同Run调试台继续核对',exact:true}).getAttribute('href'),'/manage/debug?run=run_contract');assert.equal(writes,0);}));

test('诊断读取中定位变化，晚到旧对象结果不得回填',()=>scenario(async page=>{
 await inspect(page);let release;const pending=new Promise(resolve=>release=resolve);let requested;const started=new Promise(resolve=>requested=resolve);
 await page.route('**/v1/runs/run_contract/inspector',async route=>{requested();await pending;await route.fulfill({json:{run_id:'run_contract',last_seq:0,state:'auth-required',mode:'inline',elapsed_ms:null,tokens:null,cost:null,state_path:[],checkpoints:[],event_scan_complete:true,lease_epoch:1,fault_drill:{status:'none',takeover_evidence:false,kill_within_60s_verified:false}}});});
 await button(page,'读取检查点与运行诊断').click();await started;
 // Inject an input event to exercise the stale-response invariant even while
 // normal controls are disabled during the read.
 await page.getByLabel('Run ID',{exact:true}).evaluate(input=>{input.value='run_other';input.dispatchEvent(new Event('input',{bubbles:true}));});release();
 await page.getByRole('alert').filter({hasText:'旧诊断未显示'}).waitFor();assert.equal(await page.getByRole('region',{name:'运行详情',exact:true}).count(),0);
 await inspect(page);assert.equal(await page.getByRole('region',{name:'Run检查点与状态路径',exact:true}).count(),0);
}));
