/** Real UI mainline: no route mocks, page.request, API seeding or hidden response extraction. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
import {join,resolve} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {browser,profile,apply} from './support.mjs';
let engine,tokens;
const evidence=resolve(process.env.R2_FUNCTIONAL_EVIDENCE||'docs/evidence/r2-functional-20261106');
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
 await button(page,'检查当前版本用例兼容性').click();await page.getByRole('heading',{name:'可复用，仍需回归',exact:true}).waitFor();
 await page.getByLabel('我明确授权执行此冻结数据集的回归',{exact:true}).check();
 await button(page,'显式启动质量回归').click();
 const end=Date.now()+20000;while(Date.now()<end){await button(page,'只读核对回归状态').click();if(await page.getByRole('status').filter({hasText:/回归 .* · COMPLETED ·/}).count())break;await sleep(100);}
 await button(page,'重新核验质量报告').click();
 const report=page.getByRole('region',{name:'可信质量报告',exact:true});
 await report.getByText('当前报告满足本批质量闸门',{exact:true}).waitFor();
 await report.getByText('runtime-quality-v1',{exact:true}).waitFor();
 const reference=(await report.innerText()).match(/quality:[a-f0-9-]{36}/)?.[0];assert.ok(reference);
 const datasetId=await page.getByLabel('读取质量数据集ID',{exact:true}).inputValue();
 await link(page,'返回发布并核验质量引用').click();
 await page.getByRole('heading',{name:new RegExp('^'+id+'@'+version+' · published$')}).waitFor();
 assert.equal(await page.getByLabel('真实评测引用',{exact:true}).inputValue(),reference);
 await button(page,'只读重算评测结果').click();
 await page.getByRole('heading',{name:'当前策略重算 · passed',exact:true}).waitFor();
 await page.getByLabel('灰度比例',{exact:true}).fill('100');
 await button(page,'检查并调整灰度').click();await button(page,'确认执行上述变更').click();
 await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();return {reference,datasetId};
}
async function scenario(name,fn){
 const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));
 const page=await context.newPage();page.setDefaultTimeout(10000);const stages=[],wire=[];const mark=(stage,data={})=>stages.push({stage,...data});
 page.on('response',response=>{const u=new URL(response.url());if(u.hostname==='127.0.0.1'&&/^\/(console|v1)\//.test(u.pathname))wire.push({method:response.request().method(),path:u.pathname,status:response.status()});});
 try{await fn({page,mark,wire});mark('PASSED');}
 catch(error){mark('FAILED',{message:error.message});await picture(page,name+'-failure');throw error;}
 finally{await writeFile(join(evidence,name+'-ui.json'),JSON.stringify({scope:'Only UI business actions; identities from disposable fixture',stages,wire},null,2)+'\n');await context.close();}
}

async function releaseReusedDataset(page,id,version,datasetId){
 await page.goto(profile.url+'/manage/evaluations?agent='+encodeURIComponent(id)+'&version='+version);
 await page.getByLabel('质量链用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用质量链身份并清空旧数据').click();
 await page.getByLabel('读取质量数据集ID',{exact:true}).fill(datasetId);await button(page,'只读加载数据集').click();
 await page.getByRole('status').filter({hasText:/当前数据集.*frozen/}).waitFor();
 await page.getByLabel('质量候选版本',{exact:true}).fill(version);await button(page,'读取候选版本信息').click();
 await page.getByRole('status').filter({hasText:'候选已读取：'+id+' / '+version}).waitFor();
 await button(page,'检查当前版本用例兼容性').click();const compatibility=page.getByRole('region',{name:'冻结用例兼容性',exact:true});
 await compatibility.getByRole('heading',{name:'可复用，仍需回归',exact:true}).waitFor();await picture(page,'functional-v2-reuse-ready');
 assert.equal(await page.getByLabel('读取质量数据集ID',{exact:true}).inputValue(),datasetId);
 await page.getByLabel('我明确授权执行此冻结数据集的回归',{exact:true}).check();await button(page,'显式启动质量回归').click();
 const end=Date.now()+20000;while(Date.now()<end){await button(page,'只读核对回归状态').click();if(await page.getByRole('status').filter({hasText:/回归 .* · COMPLETED ·/}).count())break;await sleep(100);}
 await button(page,'重新核验质量报告').click();const report=page.getByRole('region',{name:'可信质量报告',exact:true});
 await report.getByText('当前报告满足本批质量闸门',{exact:true}).waitFor();const reference=(await report.innerText()).match(/quality:[a-f0-9-]{36}/)?.[0];assert.ok(reference);
 await picture(page,'functional-v2-reused-report');await link(page,'返回发布并核验质量引用').click();
 await page.getByRole('heading',{name:new RegExp('^'+id+'@'+version+' · published$')}).waitFor();
 assert.equal(await page.getByLabel('真实评测引用',{exact:true}).inputValue(),reference);
 await button(page,'只读重算评测结果').click();await page.getByRole('heading',{name:'当前策略重算 · passed',exact:true}).waitFor();
 await page.getByLabel('灰度比例',{exact:true}).fill('100');await button(page,'检查并调整灰度').click();await button(page,'确认执行上述变更').click();
 await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();await picture(page,'functional-v2-reused-release');return reference;
}
test('功能主线真实UI：v1固化冻结放量→复制v2→原冻结集兼容预检→真实新回归报告→v2放量',{timeout:150000},()=>scenario('functional-reuse',async({page,mark,wire})=>{
 const id='ui-functional-'+Date.now();await createDraft(page,id);await draftDebug(page);await prepublish(page,id,'1');
 const source=await formalRun(page,id,'1');const first=await quality(page,id,'1');mark('v1_actual_source_capture_freeze_regression_release',{agent:id,source,dataset:first.datasetId,report:first.reference});
 const row=page.getByRole('row').filter({has:page.getByRole('cell',{name:id,exact:true})}).filter({has:page.getByRole('cell',{name:'1',exact:true})});
 await row.getByRole('link',{name:'复制为新草稿',exact:true}).click();await page.getByRole('status').filter({hasText:'已复制发布快照'}).waitFor();
 await page.getByLabel('版本',{exact:true}).fill('2');await page.getByRole('button',{name:/4.*发布范围/}).click();await button(page,'保存草稿').click();
 await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();await link(page,'前往评测与发布').click();await prepublish(page,id,'2');
 const second=await releaseReusedDataset(page,id,'2',first.datasetId);assert.notEqual(first.reference,second);
 mark('v2_reused_original_frozen_dataset_with_new_regression_and_report',{agent:id,dataset:first.datasetId,report:second});
 assert.equal(wire.filter(r=>r.method==='POST'&&r.path==='/v1/quality/datasets'&&r.status===201).length,1);
 assert.equal(wire.filter(r=>r.method==='POST'&&r.path==='/v1/quality/regressions'&&r.status<300).length,2);
 assert.equal(wire.filter(r=>r.method==='GET'&&r.path.endsWith('/compatibility')&&r.status===200).length,2);
}));

test('功能主线真实UI：实际RAG冻结来源→v2移除挂载→需重新固化且不执行无效回归',{timeout:150000},()=>scenario('functional-rag-recapture',async({page,mark,wire})=>{
 const id='ui-functional-rag-'+Date.now();
 await page.goto(profile.url+'/manage/knowledge');
 await page.getByLabel('RAG用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用知识库身份').click();
 await page.getByLabel('合成TXT文档',{exact:true}).setInputFiles({name:'functional-policy.txt',mimeType:'text/plain',buffer:Buffer.from('星河合成设备保修期限为三十个月。仅限本地测试。\n'+('合成说明：此文档无真实业务数据。\n'.repeat(40)))});
 await page.getByLabel('我确认仅上传本地合成文档',{exact:true}).check();await button(page,'上传并解析索引').click();
 const index=page.getByRole('region',{name:'当前知识索引',exact:true});await index.waitFor();
 const documentId=(await index.innerText()).match(/[a-f0-9]{8}-[a-f0-9-]{27}/)?.[0];assert.ok(documentId);mark('uploaded-indexed',{documentId});
 await button(page,'读取解析片段').click();await page.getByText(/片段 2 · 字符/).waitFor();
 await page.getByLabel('检索问题',{exact:true}).fill('星河保修期限');await button(page,'检索知识').click();await page.getByRole('heading',{name:'命中相关知识',exact:true}).waitFor();mark('retrieved');
 await picture(page,'rag-index-search');await link(page,'前往Agent配置并挂载').click();
 await page.getByLabel('Agent 名称',{exact:true}).fill('合成RAG助理');await page.getByLabel('Agent ID',{exact:true}).fill(id);await page.getByLabel('所属部门',{exact:true}).fill('本地合成');await page.getByLabel('Owner',{exact:true}).fill('alice');
 await button(page,'下一步').click();await page.getByLabel('系统提示词',{exact:true}).fill('仅根据合成索引摘录回答。');await button(page,'下一步').click();
 await page.getByLabel('目录用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'核验知识库传入版本').click();await page.getByLabel('RAG文档索引',{exact:true}).waitFor();await button(page,'应用所选RAG索引挂载').click();
 await page.getByText('已在表单绑定固定RAG索引并显式关闭工具/Skill；请保存草稿。',{exact:true}).waitFor();await button(page,'下一步').click();await button(page,'保存草稿').click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();mark('mounted-saved',{agent:id});
 await link(page,'前往评测与发布').click();await page.getByLabel('资源发布用户令牌',{exact:true}).fill(tokens.alice);await prepublish(page,id,'1');

 await formalRun(page,id,'1','星河保修期限');const first=await quality(page,id,'1');mark('keyword_rag_actual_capture_frozen_release',{agent:id,dataset:first.datasetId,report:first.reference});
 const row=page.getByRole('row').filter({has:page.getByRole('cell',{name:id,exact:true})}).filter({has:page.getByRole('cell',{name:'1',exact:true})});
 await row.getByRole('link',{name:'复制为新草稿',exact:true}).click();await page.getByRole('status').filter({hasText:'已复制发布快照'}).waitFor();
 await page.getByLabel('版本',{exact:true}).fill('2');await page.getByRole('button',{name:/3.*能力配置/}).click();await button(page,'移除此RAG索引挂载').click();
 await page.getByRole('button',{name:/4.*发布范围/}).click();await button(page,'保存草稿').click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
 await link(page,'前往评测与发布').click();await prepublish(page,id,'2');
 await page.goto(profile.url+'/manage/evaluations?agent='+encodeURIComponent(id)+'&version=2');
 await page.getByLabel('质量链用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用质量链身份并清空旧数据').click();
 await page.getByLabel('读取质量数据集ID',{exact:true}).fill(first.datasetId);await button(page,'只读加载数据集').click();await page.getByRole('status').filter({hasText:/当前数据集.*frozen/}).waitFor();
 await page.getByLabel('质量候选版本',{exact:true}).fill('2');await button(page,'读取候选版本信息').click();await page.getByRole('status').filter({hasText:'候选已读取：'+id+' / 2'}).waitFor();
 await button(page,'检查当前版本用例兼容性').click();const compatibility=page.getByRole('region',{name:'冻结用例兼容性',exact:true});
 await compatibility.getByRole('heading',{name:'需要重新固化用例',exact:true}).waitFor();
 assert.equal(await page.getByLabel('读取质量数据集ID',{exact:true}).inputValue(),first.datasetId);
 assert.equal(await page.getByLabel('我明确授权执行此冻结数据集的回归',{exact:true}).isDisabled(),true);assert.equal(await button(page,'显式启动质量回归').isDisabled(),true);
 const recapture=compatibility.getByRole('link');assert.match(await recapture.getAttribute('href'),new RegExp('agent='+id+'&version=2'));
 await picture(page,'functional-rag-recapture-required');mark('removed_rag_requires_recapture_without_new_regression',{agent:id,dataset:first.datasetId});
 assert.equal(wire.filter(r=>r.method==='POST'&&r.path==='/v1/quality/regressions'&&r.status<300).length,1);
}));
