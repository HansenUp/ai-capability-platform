/** Real UI mainline: no route mocks, page.request, API seeding or hidden response extraction. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
import {join,resolve} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {browser,profile,apply} from './support.mjs';
let engine,tokens;
const evidence=resolve(process.env.R2_MAINLINE_EVIDENCE||'docs/evidence/r2-mainline-20261106');
before(async()=>{engine=await browser();tokens=JSON.parse(await readFile(profile.tokens,'utf8'));await mkdir(join(evidence,'shots'),{recursive:true});});
after(async()=>engine?.close());
const button=(page,name)=>page.getByRole('button',{name,exact:true});
const link=(page,name)=>page.getByRole('link',{name,exact:true});
async function picture(page,name){await page.screenshot({path:join(evidence,'shots',name+'.png'),fullPage:false});}
async function receipt(page){await button(page,'预览本人确认收口').click();await button(page,'确认收口此回执').click();}
async function readState(page,id,state){
 const end=Date.now()+20000,heading=page.getByRole('heading',{name:new RegExp('^'+id+' ·')});
 do{await button(page,'读取 Run 与待办卡片').click();await heading.waitFor({timeout:5000});if((await heading.innerText()).startsWith(id+' · '+state+' ·'))return;await sleep(100);}while(Date.now()<end);
 assert.fail('页面读回Run未到达预期状态 '+state+'，当前：'+await heading.innerText());
}
async function createDraft(page,id,version='1',tools=[]){
 await page.goto(profile.url+'/manage/builder');
 await page.getByLabel('Agent 名称',{exact:true}).fill('主线合成助理 '+id);
 await page.getByLabel('Agent ID',{exact:true}).fill(id);
 await page.getByLabel('版本',{exact:true}).fill(version);
 await page.getByLabel('所属部门',{exact:true}).fill('本地合成验收');
 await page.getByLabel('Owner',{exact:true}).fill('alice');
 await button(page,'下一步').click();
 await page.getByLabel('系统提示词',{exact:true}).fill('只处理本地公开合成输入；不连接真实业务。');
 await button(page,'下一步').click();
 await page.getByText('高级配置（保留扩展字段）',{exact:true}).click();
 await page.getByLabel('原始扩展配置 JSON',{exact:true}).fill(JSON.stringify({data_class:'public',tools,...(tools.length?{user_input:true}:{})}));
 await button(page,'下一步').click();await button(page,'保存草稿').click();
 await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
}
async function draftDebug(page){
 await link(page,'调试此已保存草稿').click();
 await page.getByLabel('草稿调试用户令牌',{exact:true}).fill(tokens.alice);
 await button(page,'核对调试用户身份').click();await button(page,'读取草稿快照').click();
 await page.getByText(/快照 [a-f0-9]{64}/).waitFor();
 await page.getByRole('checkbox',{name:'确认仅使用本机Mock替身，源模型配置不被实际调用',exact:true}).check();
 await page.getByLabel('草稿调试输入',{exact:true}).fill('MAINLINE_PUBLIC_GREETING');
 await button(page,'登记草稿试跑（尚未执行）').click();await button(page,'确认本次草稿调试操作').click();
 await button(page,'执行已登记草稿一次').click();await button(page,'确认本次草稿调试操作').click();
 await button(page,'读取持久调试事件').click();await button(page,'本人确认调试回执').click();await button(page,'确认本次草稿调试操作').click();
 await link(page,'前往0%候选预发布').click();
}
async function prepublish(page,id,version){
 await page.getByRole('heading',{name:new RegExp('^'+id+'@'+version+' · draft$')}).waitFor();
 await page.getByText('当前使用持久化质量报告；请从评测中心取得 quality: 引用，发布时重验版本、证据和阈值。',{exact:true}).waitFor();
 assert.equal(await page.getByLabel('显式确认开发态评测通过（非真实评测验收）',{exact:true}).count(),0);
 // Exercise the actual baseline blocker: a failed empty-reference read must not disable a safe0% candidate.
 await button(page,'只读重算评测结果').click();
 await button(page,'清空旧引用并准备0%候选').click();
 await page.getByLabel('灰度白名单（每行或逗号分隔）',{exact:true}).fill('human:alice');
 assert.equal(await page.getByLabel('灰度比例',{exact:true}).inputValue(),'0');
 await button(page,'检查并发布').click();await button(page,'确认执行上述变更').click();
 await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();
 await page.getByRole('heading',{name:new RegExp('^'+id+'@'+version+' · published$')}).waitFor();
}
async function formalRun(page,id,version,text='MAINLINE_PUBLIC_GREETING'){
 await link(page,'试跑此正式候选版本').click();await apply(page,tokens.alice);
 await button(page,'使用发布页 Agent（不创建任务）').click();
 assert.equal(await page.getByLabel('Agent ID',{exact:true}).inputValue(),id);
 await page.getByLabel('消息',{exact:true}).fill(text);await button(page,'登记新 Run（尚未创建）').click();
 await button(page,'确认执行已登记创建一次').click();await button(page,'预览本人确认收口').waitFor();
 const runId=await page.getByLabel('Run ID',{exact:true}).inputValue();assert.ok(runId);
 await receipt(page);await readState(page,runId,'completed');
 await link(page,'将此正式Run固化为评测用例').click();
 await page.getByLabel('质量来源Run ID',{exact:true}).waitFor();
 assert.equal(new URL(page.url()).searchParams.get('run'),runId);
 return runId;
}
async function quality(page,id,version){
 await page.getByLabel('质量链用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用质量链身份并清空旧数据').click();
 await button(page,'读取来源Run信息').click();
 await page.getByRole('status').filter({hasText:'来源已读取：'+id+' / '+version}).waitFor();
 assert.match(await page.getByLabel('质量来源最后事件序号',{exact:true}).inputValue(),/^[1-9][0-9]*$/);
 await button(page,'生成脱敏预览').click();
 await page.getByRole('heading',{name:'2 · 核对将保存的内容',exact:true}).waitFor();
 await page.getByLabel('我已核对脱敏内容，并明确授权固化此用例',{exact:true}).check();
 await button(page,'确认固化用例').click();await page.getByRole('status').filter({hasText:'已固化用例：'}).waitFor();
 assert.equal(await page.getByLabel('质量评测Agent ID',{exact:true}).inputValue(),id);
 await page.getByLabel('质量数据集名称',{exact:true}).fill('主线公开文本 '+id+' v'+version);
 await button(page,'创建私有数据集').click();await page.getByRole('status').filter({hasText:'当前数据集'}).waitFor();
 await button(page,'冻结当前数据集').click();await page.getByRole('status').filter({hasText:/当前数据集.*frozen/}).waitFor();
 assert.equal(await page.getByLabel('质量候选版本',{exact:true}).inputValue(),version);
 await button(page,'读取候选版本信息').click();
 await page.getByRole('status').filter({hasText:'候选已读取：'+id+' / '+version}).waitFor();
 assert.match(await page.getByLabel('质量候选配置指纹',{exact:true}).inputValue(),/^[a-f0-9]{64}$/);
 await page.getByLabel('我明确授权执行此冻结数据集的回归',{exact:true}).check();
 await button(page,'显式启动质量回归').click();
 const end=Date.now()+20000;while(Date.now()<end){await button(page,'只读核对回归状态').click();if(await page.getByRole('status').filter({hasText:/回归 .* · COMPLETED ·/}).count())break;await sleep(100);}
 await button(page,'重新核验质量报告').click();
 const report=page.getByRole('region',{name:'可信质量报告',exact:true});
 await report.getByText('当前报告满足本批质量闸门',{exact:true}).waitFor();
 await report.getByText('runtime-quality-v1',{exact:true}).waitFor();
 const reference=(await report.innerText()).match(/quality:[a-f0-9-]{36}/)?.[0];assert.ok(reference);
 await link(page,'返回发布并核验质量引用').click();
 await page.getByRole('heading',{name:new RegExp('^'+id+'@'+version+' · published$')}).waitFor();
 assert.equal(await page.getByLabel('真实评测引用',{exact:true}).inputValue(),reference);
 await button(page,'只读重算评测结果').click();
 await page.getByRole('heading',{name:'当前策略重算 · passed',exact:true}).waitFor();
 await page.getByLabel('灰度比例',{exact:true}).fill('100');
 await button(page,'检查并调整灰度').click();await button(page,'确认执行上述变更').click();
 await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();return reference;
}
async function scenario(name,fn){
 const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));
 const page=await context.newPage();page.setDefaultTimeout(10000);const stages=[],wire=[];const mark=(stage,data={})=>stages.push({stage,...data});
 page.on('response',response=>{const u=new URL(response.url());if(u.hostname==='127.0.0.1'&&/^\/(console|v1)\//.test(u.pathname))wire.push({method:response.request().method(),path:u.pathname,status:response.status()});});
 try{await fn({page,mark,wire});mark('PASSED');}
 catch(error){mark('FAILED',{message:error.message});await picture(page,name+'-failure');throw error;}
 finally{await writeFile(join(evidence,name+'-ui.json'),JSON.stringify({scope:'Only UI business actions; identities from disposable fixture',stages,wire},null,2)+'\n');await context.close();}
}
test('主线真实UI：新建→草稿调试→0%候选→正式Run→固化冻结回归→formal放量→版本切换与回滚审计',{timeout:150000},()=>scenario('mainline-quality',async({page,mark,wire})=>{
 const id='ui-mainline-'+Date.now();await createDraft(page,id);mark('draft_created_ui',{agent:id,version:'1'});
 await draftDebug(page);mark('draft_debug_completed_and_receipt_closed_ui');
 await prepublish(page,id,'1');mark('prepublished_zero_percent_ui');
 const run1=await formalRun(page,id,'1');mark('source_formal_run_completed_ui',{run_id:run1});
 const ref1=await quality(page,id,'1');mark('quality_capture_frozen_regressed_and_released_ui',{report:ref1});await picture(page,'mainline-v1-released');
 const row1=page.getByRole('row').filter({has:page.getByRole('cell',{name:id,exact:true})}).filter({has:page.getByRole('cell',{name:'1',exact:true})});
 await row1.getByRole('link',{name:'复制为新草稿',exact:true}).click();
 await page.getByRole('status').filter({hasText:'已复制发布快照'}).waitFor();await page.getByLabel('版本',{exact:true}).fill('2');
 await page.getByRole('button',{name:/4.*发布范围/}).click();await button(page,'保存草稿').click();
 await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();await link(page,'前往评测与发布').click();
 await prepublish(page,id,'2');const run2=await formalRun(page,id,'2');const ref2=await quality(page,id,'2');
 mark('second_version_same_agent_formal_release_ui',{run_id:run2,report:ref2});
 const target=page.getByRole('row').filter({has:page.getByRole('cell',{name:id,exact:true})}).filter({has:page.getByRole('cell',{name:'1',exact:true})});
 await target.getByRole('button',{name:'评测与发布',exact:true}).click();await button(page,'检查回滚').click();await button(page,'确认执行上述变更').click();
 await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();mark('rolled_back_to_first_verified_version_ui');
 await page.getByRole('navigation',{name:'域内导航',exact:true}).getByRole('link',{name:'操作审计',exact:true}).click();
 await page.getByLabel('对象',{exact:true}).fill(id+'@1');await page.getByLabel('动作',{exact:true}).fill('agent.rollback');await button(page,'查询审计记录').click();
 await page.getByRole('cell',{name:'agent.rollback',exact:true}).waitFor();mark('rollback_audit_visible_ui');await picture(page,'mainline-rollback-audit');
 assert.equal(wire.filter(r=>r.method==='POST'&&r.path==='/console/agents'&&r.status===201).length,2);
 assert.ok(wire.some(r=>r.path==='/v1/quality/regressions'&&r.method==='POST'&&r.status<300));
}));
test('主线审批分支真实UI：新建工具候选→Alice正式Run→Bob预演批准→Alice补充输入→同Run终态',{timeout:90000},()=>scenario('mainline-approval',async({page,mark})=>{
 const id='ui-approval-'+Date.now();await createDraft(page,id,'1',['ticket.close_batch']);await link(page,'前往评测与发布').click();await prepublish(page,id,'1');
 mark('tool_candidate_created_and_zero_prepublished_ui',{agent:id});
 await link(page,'试跑此正式候选版本').click();await apply(page,tokens.alice);await button(page,'使用发布页 Agent（不创建任务）').click();await page.getByLabel('消息',{exact:true}).fill('S12_E2E_APPROVAL_THEN_INPUT');
 await button(page,'登记新 Run（尚未创建）').click();await button(page,'确认执行已登记创建一次').click();await button(page,'预览本人确认收口').waitFor();
 const runId=await page.getByLabel('Run ID',{exact:true}).inputValue();await receipt(page);await readState(page,runId,'auth-required');mark('alice_run_waiting_approval_ui',{run_id:runId});
 await page.getByRole('navigation',{name:'域内导航',exact:true}).getByRole('link',{name:'审批中心',exact:true}).click();await page.getByRole('heading',{name:'审批中心',exact:true}).waitFor();await apply(page,tokens.bob);await page.getByLabel('Run ID',{exact:true}).fill(runId);await readState(page,runId,'auth-required');
 await page.getByRole('region',{name:'持久影响预演',exact:true}).getByText(/服务端已保存预演/).waitFor();
 await button(page,'预览批准').click();await button(page,'确认登记一次').click();await button(page,'确认执行已登记批准一次').click();await receipt(page);await readState(page,runId,'input-required');mark('bob_approved_same_run_ui');
 await apply(page,tokens.alice);await page.getByLabel('Run ID',{exact:true}).fill(runId);await readState(page,runId,'input-required');
 const answer=page.locator('section.card').filter({has:page.getByRole('heading',{name:/输入补充：answer/})});await answer.locator('textarea').fill(JSON.stringify({id:'MAINLINE_CONFIRMED'}));await answer.getByRole('button',{name:'登记回答一次',exact:true}).click();await button(page,'确认执行已登记回答一次').click();await receipt(page);await readState(page,runId,'completed');
 assert.equal(await page.locator('.tool-timeline li').filter({hasText:'tool.executed'}).count(),1);mark('same_run_completed_with_one_tool_execution_ui');await picture(page,'mainline-approval-completed');
}));
