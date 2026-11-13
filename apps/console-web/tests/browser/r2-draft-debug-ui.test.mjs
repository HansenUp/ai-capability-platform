import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>{engine=await browser();});after(async()=>engine?.close());
const version={agent_id:'draft-ui-source',version:'1',status:'draft',system_prompt:'演示角色',model_alias:'default-chat',harness:'mock',config:{tools:['echo']},canary:{percent:100,allowlist:[]},eval_run_ref:null};
const digest='a'.repeat(64),fingerprint='b'.repeat(64);
async function fixture(fn,config=version.config,otherVersions=[]){const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(6000);let row=null,loseExecute=false;const writes=[],errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/v1/workbench/identity',route=>route.fulfill({json:{protocol:'workbench-v1',auth_method:'user',subject:'human:alice',tenant_id:'default'}}));
 await page.route('**/console/**',async route=>{const request=route.request(),path=new URL(request.url()).pathname;
 if(request.method()==='POST')writes.push({path,body:request.postDataJSON()});
 if(path==='/console/agents')return route.fulfill({json:[{...version,config},...otherVersions]});
 if(path.endsWith('/debug-readiness'))return route.fulfill({json:{agent_id:path.split('/')[3],version:path.split('/')[5],config_digest:digest}});
 if(path==='/console/draft-debug/attempts'&&request.method()==='GET')return route.fulfill({json:{protocol:'isolated-draft-debug-v1',active:row&&!row.acknowledged?row:null,other_workbench_active:false}});
 if(path==='/console/draft-debug/attempts'&&request.method()==='POST'){const body=request.postDataJSON();row={protocol:'isolated-draft-debug-v1',attempt_id:body.attempt_id,debug_id:'debug_abcdef',source_agent:version.agent_id,source_version:'1',snapshot_digest:digest,fingerprint,status:'PREPARED',revision:1,acknowledged:false,execution_mode:'mock_only',formal_run:false,execution_started_at:null,result:null};return route.fulfill({json:row});}
 if(path.endsWith('/execute')){row={...row,status:'COMMITTED',revision:row.revision+1,execution_started_at:'2026-11-05T00:00:00Z',result:{text:'hello mock',usage:{input_tokens:4,output_tokens:6},elapsed_ms:2,cost:null,external_effect:false}};if(loseExecute){loseExecute=false;return route.abort();}return route.fulfill({json:row});}
 if(path.endsWith('/acknowledge')){const body=request.postDataJSON();row={...row,status:body.cancel_prepared?'CANCELED':row.status,revision:row.revision+1,acknowledged:true};return route.fulfill({json:row});}
 if(path.endsWith('/events'))return route.fulfill({json:{debug_id:row.debug_id,snapshot_digest:digest,items:row.status==='COMMITTED'?[{seq:1,type:'text.delta',payload:{delta:'hello mock'},ts:'2026-11-05T00:00:00Z'},{seq:2,type:'tool.result',payload:{tool:'echo',output:{message:'演示'},external_effect:false},ts:'2026-11-05T00:00:00Z'}]:[]}});
 if(path.endsWith('/stream')){const items=[{seq:1,type:'text.delta',payload:{delta:'hello mock'},ts:'2026-11-05T00:00:00Z'},{seq:2,type:'tool.result',payload:{tool:'echo',output:{message:'演示'},external_effect:false},ts:'2026-11-05T00:00:00Z'}];return route.fulfill({contentType:'text/event-stream',body:items.map(e=>'event: '+e.type+'\nid: '+e.seq+'\ndata: '+JSON.stringify(e)+'\n\n').join('')+'event: done\ndata: '+JSON.stringify({debug_id:row.debug_id,status:row.status})+'\n\n'});}
 if(path.endsWith('/case'))return route.fulfill({json:{case_id:'private-case',label:'样例',snapshot_digest:digest,visibility:'private_owner',synthetic:true,formal_evaluation_evidence:false}});
 if(path.startsWith('/console/draft-debug/attempts/'))return route.fulfill({json:row});
 return route.fulfill({status:404,json:{detail:'unconfigured fixture'}});
 });
 try{await page.goto(profile.url+'/manage/draft-debug?agent=draft-ui-source&version=1');await fn({page,writes,setLoseExecute:()=>loseExecute=true});assert.deepEqual(errors,[]);}finally{await context.close();}}
async function ready(page){await page.getByLabel('草稿调试用户令牌',{exact:true}).fill('fixture-user-token');await page.getByRole('button',{name:'核对调试用户身份',exact:true}).click();await page.getByRole('button',{name:'读取草稿快照',exact:true}).click();await page.getByText('快照 '+digest,{exact:true}).waitFor();await page.getByRole('checkbox',{name:'确认仅使用本机Mock替身，源模型配置不被实际调用',exact:true}).check();}
async function prepare(page){await page.getByRole('button',{name:'登记草稿试跑（尚未执行）',exact:true}).click();await page.getByRole('button',{name:'确认本次草稿调试操作',exact:true}).click();await page.getByRole('button',{name:'执行已登记草稿一次',exact:true}).waitFor();}
test('草稿调试页面：浏览不写，登记取消不执行，实际执行后本人ACK并显式固化私有样例',()=>fixture(async({page,writes})=>{
 assert.equal(writes.length,0);await ready(page);await prepare(page);assert.equal(writes.length,1);assert.equal(writes[0].body.expected_digest,digest);assert.equal(Object.hasOwn(writes[0].body,'snapshot'),false);await page.getByRole('button',{name:'执行已登记草稿一次',exact:true}).click();await page.getByRole('button',{name:'取消本次确认',exact:true}).click();assert.equal(writes.length,1);await page.getByRole('button',{name:'执行已登记草稿一次',exact:true}).click();await page.getByRole('button',{name:'确认本次草稿调试操作',exact:true}).click();await page.getByText('hello mock',{exact:true}).waitFor();await page.getByRole('button',{name:'跟随调试输出',exact:true}).click();await page.getByText('#2 tool.result',{exact:true}).waitFor();await page.getByRole('button',{name:'本人确认调试回执',exact:true}).click();await page.getByRole('button',{name:'确认本次草稿调试操作',exact:true}).click();await page.getByLabel('私有样例名称',{exact:true}).fill('样例');await page.getByRole('checkbox',{name:'确认只保留本人合成调试输入和输出',exact:true}).check();await page.getByRole('button',{name:'预览固化私有样例',exact:true}).click();await page.getByRole('button',{name:'确认本次草稿调试操作',exact:true}).click();await page.getByRole('status').filter({hasText:'已固化本人私有合成样例'}).waitFor();assert.deepEqual(writes.map(r=>r.path.split('/').at(-1)),['attempts','execute','acknowledge','case']);assert.deepEqual(await page.evaluate(()=>[localStorage.length,sessionStorage.length]),[0,0]);
}));
test('草稿执行丢响应后只读恢复原回执，不重投或创建第二登记',()=>fixture(async({page,writes,setLoseExecute})=>{
 await ready(page);await prepare(page);setLoseExecute();await page.getByRole('button',{name:'执行已登记草稿一次',exact:true}).click();await page.getByRole('button',{name:'确认本次草稿调试操作',exact:true}).click();await page.getByRole('alert').waitFor();assert.equal(writes.length,2);await page.getByRole('button',{name:'只读恢复原调试回执',exact:true}).click();await page.getByText('hello mock',{exact:true}).waitFor();assert.equal(writes.length,2);assert.equal(await page.getByRole('button',{name:'执行已登记草稿一次',exact:true}).count(),0);await page.getByRole('button',{name:'读取持久调试事件',exact:true}).click();await page.getByText('#2 tool.result',{exact:true}).waitFor();assert.equal(writes.length,2);
}));
test('草稿未执行登记可显式取消并本人收口，不调用执行端点',()=>fixture(async({page,writes})=>{
 await ready(page);await prepare(page);await page.getByRole('button',{name:'取消未执行登记',exact:true}).click();await page.getByRole('button',{name:'确认本次草稿调试操作',exact:true}).click();await page.getByText('本次命令回执已确认；Run是否完成以当前权威状态为准。可继续管理原Run，或登记新的草稿试跑。',{exact:true}).waitFor();assert.deepEqual(writes.map(r=>r.path.split('/').at(-1)),['attempts','acknowledge']);assert.equal(writes[1].body.cancel_prepared,true);
}));

test('挂载与RAG草稿不登记Echo，可核对快照后进入0%候选',()=>fixture(async({page,writes})=>{
 await ready(page);
 const scope=page.getByRole('region',{name:'草稿执行范围',exact:true});
 await scope.getByRole('heading',{name:'此草稿需在0%候选中验证',exact:true}).waitFor();
 assert.equal(await page.getByRole('button',{name:'登记草稿试跑（尚未执行）',exact:true}).isDisabled(),true);
 const next=page.getByRole('link',{name:'前往0%候选预发布',exact:true});
 assert.equal(await next.getAttribute('href'),'/manage/releases?agent=draft-ui-source&version=1');
 assert.deepEqual(writes,[]);
},{tools:[],synthetic_rag:{},resource_mounts:[{resource_id:'synthetic-doc'}]}));
test('令牌编辑清除旧输出与发布入口，未决登记只能重新核对身份恢复',()=>fixture(async({page,writes})=>{
 await ready(page);await prepare(page);
 await page.getByRole('button',{name:'执行已登记草稿一次',exact:true}).click();
 await page.getByRole('button',{name:'确认本次草稿调试操作',exact:true}).click();
 await page.getByText('hello mock',{exact:true}).waitFor();
 const original=await page.getByLabel('原登记 ID',{exact:true}).inputValue();
 await page.getByLabel('草稿调试用户令牌',{exact:true}).fill('another-token');
 assert.equal(await page.getByText('hello mock',{exact:true}).count(),0);
 assert.equal(await page.getByRole('button',{name:'本人确认调试回执',exact:true}).count(),0);
 assert.equal(await page.getByRole('link',{name:'前往0%候选预发布',exact:true}).count(),0);
 assert.equal(await page.getByLabel('原登记 ID',{exact:true}).inputValue(),original);
 assert.equal(await page.getByRole('button',{name:'只读恢复原调试回执',exact:true}).isDisabled(),true);
 assert.equal(writes.length,2);
 await page.getByRole('button',{name:'核对调试用户身份',exact:true}).click();
 await page.getByRole('button',{name:'只读恢复原调试回执',exact:true}).click();
 await page.getByText('hello mock',{exact:true}).waitFor();
 assert.equal(writes.length,2);
}));

test('已收口草稿切换后清旧回执，新的草稿快照可继续0%候选链',()=>fixture(async({page,writes})=>{
 await ready(page);await prepare(page);
 await page.getByRole('button',{name:'取消未执行登记',exact:true}).click();
 await page.getByRole('button',{name:'确认本次草稿调试操作',exact:true}).click();
 await page.getByText('本次命令回执已确认；Run是否完成以当前权威状态为准。可继续管理原Run，或登记新的草稿试跑。',{exact:true}).waitFor();
 await page.getByLabel('已保存草稿',{exact:true}).selectOption(JSON.stringify(['other-draft','1']));
 assert.equal(await page.getByText('本次命令回执已确认；Run是否完成以当前权威状态为准。可继续管理原Run，或登记新的草稿试跑。',{exact:true}).count(),0);
 await page.getByRole('button',{name:'读取草稿快照',exact:true}).click();
 const next=page.getByRole('link',{name:'前往0%候选预发布',exact:true});
 await next.waitFor();assert.equal(await next.getAttribute('href'),'/manage/releases?agent=other-draft&version=1');
 assert.equal(writes.length,2);
},version.config,[{...version,agent_id:'other-draft'}]));
