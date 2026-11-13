/** Real UI mainline: no route mocks, page.request, API seeding or hidden response extraction. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
import {join,resolve} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {browser,profile,apply} from './support.mjs';
let engine,tokens;
const evidence=resolve(process.env.R2_RAG_FAITHFULNESS_EVIDENCE||'docs/evidence/r2-rag-faithfulness-20261106');
before(async()=>{engine=await browser();tokens=JSON.parse(await readFile(profile.tokens,'utf8'));await mkdir(join(evidence,'shots'),{recursive:true});});
after(async()=>engine?.close());
const button=(page,name)=>page.getByRole('button',{name,exact:true});
const link=(page,name)=>page.getByRole('link',{name,exact:true});
async function picture(page,name){await page.screenshot({path:join(evidence,'shots',name+'.png'),fullPage:false});}
async function assertStage(pipeline,name,enabled=true){const section=pipeline.getByRole('heading',{name,exact:true}).locator('..');if(enabled)assert.ok(await section.getByRole('row').count()>1,name+' requires actual scored candidates');else assert.equal(await section.getByRole('table').count(),0,name+' must be inactive');}
async function receipt(page){await button(page,'预览本人确认收口').click();await button(page,'确认收口此回执').click();}
async function readState(page,id,state){
 const end=Date.now()+90000,heading=page.getByRole('heading',{name:new RegExp('^'+id+' ·')});
 do{await button(page,'读取 Run 与待办卡片').click();await heading.waitFor({timeout:5000});if((await heading.innerText()).startsWith(id+' · '+state+' ·'))return;await sleep(100);}while(Date.now()<end);
 assert.fail('页面读回Run未到达预期状态 '+state+'，当前：'+await heading.innerText());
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
async function formalRun(page,id,version,text,mode,filename,evidenceTag=mode){
 await link(page,'试跑此正式候选版本').click();await apply(page,tokens.alice);
 await button(page,'使用发布页 Agent（不创建任务）').click();
 assert.equal(await page.getByLabel('Agent ID',{exact:true}).inputValue(),id);
 await page.getByLabel('消息',{exact:true}).fill(text);await button(page,'登记新 Run（尚未创建）').click();
 await button(page,'确认执行已登记创建一次').click();await button(page,'预览本人确认收口').waitFor();
 const runId=await page.getByLabel('Run ID',{exact:true}).inputValue();assert.ok(runId);
 await receipt(page);await readState(page,runId,'completed');
 const sources=page.getByRole('region',{name:'本次问答检索来源',exact:true});await sources.waitFor();assert.ok((await sources.innerText()).includes(filename));assert.match(await sources.innerText(),/(30|三十)个?月/);
 const generatedModel=sources.getByRole('region',{name:'本次实际生成模型',exact:true});await generatedModel.waitFor();const evaluationBinding=sources.getByRole('region',{name:'本次固定事实评测配置',exact:true});await evaluationBinding.waitFor();assert.match(await evaluationBinding.innerText(),/cited-claims-nli-v1/);assert.match(await evaluationBinding.innerText(),/尚未执行或通过/);await generatedModel.getByText('查看本地生成模型版本与推理参数',{exact:true}).click();const generator=JSON.parse(await generatedModel.locator('pre').innerText());assert.match(generator.model_id,/Qwen/);assert.equal(generator.parameters.temperature,0);assert.match(await generatedModel.innerText(),/回答引用：\[1\]/);const response=sources.getByRole('region',{name:'本次生成式回答',exact:true});await response.waitFor();assert.match(await response.innerText(),/(30|三十)个?月/);assert.match(await response.innerText(),/\[1\]/);
 const actualModels=sources.getByRole('region',{name:'本次实际预训练模型',exact:true});await actualModels.waitFor();await actualModels.getByText('查看锁定模型版本与推理参数',{exact:true}).click();const actual=JSON.parse(await actualModels.locator('pre').innerText());assert.match(actual.embedding.model_id,/paraphrase-multilingual-MiniLM/);assert.match(actual.reranker.model_id,/mmarco-mMiniLM/);assert.equal(actual.embedding.dimensions,384);
 const pipeline=sources.getByRole('region',{name:'检索各阶段结果',exact:true});await pipeline.waitFor();
 await assertStage(pipeline,'向量阶段');await assertStage(pipeline,'BM25阶段',mode!=='vector');await assertStage(pipeline,'RRF融合阶段',mode!=='vector');await assertStage(pipeline,'神经重排阶段',mode==='rerank');
 const pipelineDigest=(await pipeline.getByText(/^流水线摘要 /).innerText()).match(/[a-f0-9]{64}/)?.[0];assert.ok(pipelineDigest);await sources.screenshot({path:join(evidence,'shots','faithfulness-'+evidenceTag+'-formal-sources.png')});
 await link(page,'将此正式Run固化为评测用例').click();
 await page.getByLabel('质量来源Run ID',{exact:true}).waitFor();
 assert.equal(new URL(page.url()).searchParams.get('run'),runId);
 return {runId,pipelineDigest};
}
async function quality(page,id,version,mode,pipelineDigest,expectedPassed=true){
 await page.getByLabel('质量链用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用质量链身份并清空旧数据').click();
 await button(page,'读取来源Run信息').click();
 await page.getByRole('status').filter({hasText:'来源已读取：'+id+' / '+version}).waitFor();
 assert.match(await page.getByLabel('质量来源最后事件序号',{exact:true}).inputValue(),/^[1-9][0-9]*$/);
 await button(page,'生成脱敏预览').click();
 await page.getByRole('heading',{name:'2 · 核对将保存的内容',exact:true}).waitFor();
 const metadata=page.getByRole('region',{name:'RAG评测来源',exact:true});await metadata.waitFor();await metadata.getByText('查看冻结来源摘要与参数',{exact:true}).click();assert.match(await metadata.innerText(),/local-generative-rag-v4/);assert.match(await metadata.innerText(),/pipeline_digest/);assert.match(await metadata.innerText(),/stages/);const frozen=JSON.parse(await metadata.locator('pre').innerText());assert.equal(frozen.generation.evaluation.policy_version,'cited-claims-nli-v1');assert.equal(frozen.quality_evaluation.passed,expectedPassed);assert.match(frozen.quality_evaluation.model_digest,/^[a-f0-9]{64}$/);if(expectedPassed){assert.equal(frozen.quality_evaluation.scores.faithfulness,1);assert.equal(frozen.quality_evaluation.scores.citation_support,1);}const sourceAssessment=page.getByRole('region',{name:'来源答案事实评测',exact:true});await sourceAssessment.waitFor();assert.match(await sourceAssessment.innerText(),expectedPassed?/本条评测通过/:/不能按通过处理/);assert.equal(frozen.generation.status,'generated');assert.deepEqual(frozen.generation.citation_refs,[1]);assert.ok(frozen.generation.input_tokens>0&&frozen.generation.output_tokens>0);assert.match(frozen.generation.model_manifest.model_id,/Qwen/);assert.equal(frozen.search.mode,mode==='vector'?'vector':'hybrid');assert.equal(frozen.search.rerank,mode==='rerank');assert.equal(frozen.pipeline_digest,pipelineDigest);assert.match(frozen.search.neural.embedding_digest,/^[a-f0-9]{64}$/);assert.match(frozen.search.neural.reranker_digest,/^[a-f0-9]{64}$/);assert.equal(frozen.pipeline.model_manifests.embedding.manifest_digest,frozen.search.neural.embedding_digest);assert.equal(frozen.pipeline.model_manifests.reranker.manifest_digest,frozen.search.neural.reranker_digest);await metadata.screenshot({path:join(evidence,'shots','faithfulness-'+(expectedPassed?mode:'unknown')+'-capture-metadata.png')});
 await page.getByLabel('我已核对脱敏内容，并明确授权固化此用例',{exact:true}).check();
 await button(page,'确认固化用例').click();await page.getByRole('status').filter({hasText:'已固化用例：'}).waitFor();
 assert.equal(await page.getByLabel('质量评测Agent ID',{exact:true}).inputValue(),id);
 await page.getByLabel('质量数据集名称',{exact:true}).fill((expectedPassed?'主线事实评测 ':'未知事实评测 ')+id+' v'+version);
 await button(page,'创建私有数据集').click();await page.getByRole('status').filter({hasText:'当前数据集'}).waitFor();
 await button(page,'冻结当前数据集').click();await page.getByRole('status').filter({hasText:/当前数据集.*frozen/}).waitFor();
 assert.equal(await page.getByLabel('质量候选版本',{exact:true}).inputValue(),version);
 await button(page,'读取候选版本信息').click();
 await page.getByRole('status').filter({hasText:'候选已读取：'+id+' / '+version}).waitFor();
 assert.match(await page.getByLabel('质量候选配置指纹',{exact:true}).inputValue(),/^[a-f0-9]{64}$/);
 await page.getByLabel('我明确授权执行此冻结数据集的回归',{exact:true}).check();
 await button(page,'显式启动质量回归').click();
 const end=Date.now()+90000;while(Date.now()<end){await button(page,'只读核对回归状态').click();const state=page.getByRole('status').filter({hasText:/^回归 /});await state.waitFor();if(/ · COMPLETED ·/.test(await state.innerText()))break;await sleep(100);}
 await button(page,'重新核验质量报告').click();
 const report=page.getByRole('region',{name:'可信质量报告',exact:true});
 await report.getByText(expectedPassed?'当前报告满足本批质量闸门':'当前报告不能用于通过发布质量闸门',{exact:true}).waitFor();
 await report.getByText('runtime-quality-v1',{exact:true}).waitFor();
 await report.getByText('local-generative-rag-claim-entailment-citation-and-semantic-v5',{exact:true}).waitFor();
 const reference=(await report.innerText()).match(/quality:[a-f0-9-]{36}/)?.[0];assert.ok(reference);const assessment=report.getByRole('region',{name:'事实忠实度与引用支撑评测',exact:true});await assessment.waitFor();assert.match(await assessment.innerText(),/cited-claims-nli-v1/);assert.match(await assessment.innerText(),/事实忠实度/);assert.match(await assessment.innerText(),/引用支撑/);assert.match(await assessment.innerText(),/语义等价/);assert.match(await assessment.innerText(),/问答相关/);if(expectedPassed){await assessment.getByRole('heading',{name:'事实 1 · 支持',exact:true}).waitFor();assert.match(await assessment.innerText(),/选定 1 · 已评测 1 · 通过 1/);}else{assert.match(await assessment.innerText(),/通过 0/);assert.equal(await link(page,'返回发布并核验质量引用').count(),0);await assessment.screenshot({path:join(evidence,'shots','faithfulness-unknown-quality-report.png')});await page.goto(profile.url+'/manage/releases?agent='+id+'&version='+version+'&quality_ref='+encodeURIComponent(reference));await page.getByRole('heading',{name:new RegExp('^'+id+'@'+version+' · published$')}).waitFor();await page.getByLabel('资源发布用户令牌',{exact:true}).fill(tokens.alice);await button(page,'只读重算评测结果').click();const blocked=page.getByRole('heading',{name:/^当前策略重算 · /});await blocked.waitFor();assert.doesNotMatch(await blocked.innerText(),/passed$/);assert.ok(await button(page,'检查并调整灰度').isDisabled());await picture(page,'faithfulness-unknown-publication-blocked');return reference;}
 await report.screenshot({path:join(evidence,'shots','faithfulness-'+mode+'-quality-report.png')});await link(page,'返回发布并核验质量引用').click();
 await page.getByRole('heading',{name:new RegExp('^'+id+'@'+version+' · published$')}).waitFor();
 await page.getByLabel('资源发布用户令牌',{exact:true}).fill(tokens.alice);
 assert.equal(await page.getByLabel('真实评测引用',{exact:true}).inputValue(),reference);
 await button(page,'只读重算评测结果').click();
 await page.getByRole('heading',{name:'当前策略重算 · passed',exact:true}).waitFor();
 await page.getByLabel('灰度比例',{exact:true}).fill('100');
 await button(page,'检查并调整灰度').click();await button(page,'确认执行上述变更').click();
 await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();const stored=page.getByRole('row').filter({has:page.getByRole('cell',{name:id,exact:true})});await stored.getByRole('cell',{name:'100%',exact:true}).waitFor();await stored.screenshot({path:join(evidence,'shots','faithfulness-'+mode+'-persisted-release.png')});return reference;
}
async function scenario(name,fn){
 const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));
 const page=await context.newPage();page.setDefaultTimeout(90000);const stages=[],wire=[];const mark=(stage,data={})=>stages.push({stage,...data});
 page.on('response',response=>{const u=new URL(response.url());if(u.hostname==='127.0.0.1'&&/^\/(console|v1)\//.test(u.pathname))wire.push({method:response.request().method(),path:u.pathname,status:response.status()});});
 try{await fn({page,mark,wire});mark('PASSED');}
 catch(error){mark('FAILED',{message:error.message,alerts:await page.getByRole('alert').allTextContents()});await picture(page,name+'-failure');throw error;}
 finally{await writeFile(join(evidence,name+'-ui.json'),JSON.stringify({scope:'Only UI business actions; identities from disposable fixture',stages,wire},null,2)+'\n');await context.close();}
}
test('local claim entailment and cited semantic quality complete actual UI regression and publication', {timeout:600000}, async()=>scenario('rag-faithfulness-mainline',async({page,mark})=>{
 const suffix=Date.now(),filename='faithfulness-policy-'+suffix+'.txt';
 await page.goto(profile.url+'/manage/knowledge');
 await page.getByLabel('RAG用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用知识库身份').click();
 const warranty='设备保修期限为30个月。保修期内可免费维修。';const content=warranty+' '.repeat(512-warranty.length)+'今天天气晴朗适合郊游。';
 await page.getByLabel('合成TXT文档',{exact:true}).setInputFiles({name:filename,mimeType:'text/plain',buffer:Buffer.from(content)});
 await page.getByLabel('我确认仅上传本地合成文档',{exact:true}).check();await button(page,'上传并解析索引').click();
 const index=page.getByRole('region',{name:'当前知识索引',exact:true});await index.waitFor();
 const documentId=(await index.innerText()).match(/[a-f0-9]{8}-[a-f0-9-]{27}/)?.[0];assert.ok(documentId);mark('uploaded-text-indexed',{documentId,filename});
 await button(page,'读取解析片段').click();await page.getByText(/片段 2 · 字符/).waitFor();
 await button(page,'读取本地预训练模型').click();await page.getByRole('status').filter({hasText:'本地预训练模型可用'}).waitFor();
 const available=page.getByRole('region',{name:'本地预训练模型',exact:true});await available.getByText('查看固定模型与推理参数',{exact:true}).click();
 const catalog=JSON.parse(await available.locator('pre').innerText());assert.equal(catalog.available,true);assert.equal(catalog.embedding.dimensions,384);assert.match(catalog.embedding.model_id,/paraphrase-multilingual-MiniLM/);assert.match(catalog.reranker.model_id,/mmarco-mMiniLM/);mark('models-available',{embedding:catalog.embedding.model_id,embeddingManifest:catalog.embedding.manifest_digest,reranker:catalog.reranker.model_id,rerankerManifest:catalog.reranker.manifest_digest});
 await button(page,'显式构建预训练索引').click();await page.getByRole('status').filter({hasText:'固定预训练索引已构建'}).waitFor();await page.getByText('预训练索引摘要',{exact:true}).waitFor();mark('pretrained-index-built');await index.screenshot({path:join(evidence,'shots','faithfulness-pretrained-index.png')});
 const releases=[];
 for(const mode of ['rerank']){
  await page.getByLabel('知识回答方式',{exact:true}).selectOption('generative');
  await button(page,'读取本地生成模型').click();await page.getByRole('status').filter({hasText:'本地生成模型可用'}).waitFor();
  const localModel=page.getByRole('region',{name:'本地生成模型',exact:true});await localModel.getByText('查看生成模型与固定参数',{exact:true}).click();
  const generationCatalog=JSON.parse(await localModel.locator('pre').innerText());assert.equal(generationCatalog.available,true);assert.match(generationCatalog.model_id,/Qwen/);assert.match(generationCatalog.manifest_digest,/^[a-f0-9]{64}$/);mark('generation-model-available',{model:generationCatalog.model_id,manifest:generationCatalog.manifest_digest});
  await page.getByLabel('知识事实评测策略',{exact:true}).selectOption('faithfulness');await button(page,'读取本地事实评测模型').click();await page.getByRole('status').filter({hasText:'本地事实评测模型可用'}).waitFor();const evaluationCatalog=page.getByRole('region',{name:'本地事实评测模型',exact:true});await evaluationCatalog.getByText('查看事实评测模型与政策',{exact:true}).click();const evaluator=JSON.parse(await evaluationCatalog.locator('pre').innerText());assert.equal(evaluator.available,true);assert.match(evaluator.model_id,/multilingual-MiniLMv2-L6-mnli-xnli/);assert.equal(evaluator.policy.version,'cited-claims-nli-v1');assert.equal(evaluator.parameters.truncation,false);mark('actual-evaluator-selected',{model:evaluator.model_id,manifest:evaluator.manifest_digest,policy:evaluator.policy.policy_digest});await evaluationCatalog.screenshot({path:join(evidence,'shots','faithfulness-model-policy.png')});const query='设备的保修期限是多久？';
  await page.getByLabel('检索问题',{exact:true}).fill(query);await button(page,'检索知识').click();await page.getByRole('heading',{name:'命中相关知识',exact:true}).waitFor();
  const generated=page.getByRole('region',{name:'生成答案与引用证据',exact:true});await generated.waitFor();await generated.getByText('查看生成证据',{exact:true}).click();const generatedEvidence=JSON.parse(await generated.locator('pre').innerText());assert.equal(generatedEvidence.status,'generated');assert.ok(generatedEvidence.input_tokens>0&&generatedEvidence.output_tokens>0);assert.deepEqual(generatedEvidence.citation_refs,[1]);const answer=await page.locator('[aria-label="知识检索结果"] > pre').innerText();assert.match(answer,/(30|三十)个?月/);assert.match(answer,/\[1\]/);assert.notEqual(answer,warranty);mark('actual-generated-answer',{answer,generation:generatedEvidence});await picture(page,'faithfulness-knowledge-answer');
  const debug=page.getByRole('region',{name:'检索各阶段结果',exact:true});await debug.waitFor();await assertStage(debug,'向量阶段');await assertStage(debug,'BM25阶段',mode!=='vector');await assertStage(debug,'RRF融合阶段',mode!=='vector');await assertStage(debug,'神经重排阶段',mode==='rerank');
  await debug.screenshot({path:join(evidence,'shots','faithfulness-'+mode+'-search-stages.png')});mark('actual-search-stages',{mode,query});
  await link(page,'前往Agent配置并挂载').click();await page.getByLabel('Agent 名称',{exact:true}).waitFor();
  assert.equal(new URL(page.url()).searchParams.get('rag_mode'),mode==='vector'?'vector':'hybrid');assert.match(new URL(page.url()).searchParams.get('rag_embedding_digest')??'',/^[a-f0-9]{64}$/);assert.match(new URL(page.url()).searchParams.get('rag_reranker_digest')??'',/^[a-f0-9]{64}$/);
  assert.equal(new URL(page.url()).searchParams.get('rag_generation_digest'),generationCatalog.manifest_digest);assert.equal(new URL(page.url()).searchParams.get('rag_evaluation_digest'),evaluator.manifest_digest);assert.equal(new URL(page.url()).searchParams.get('rag_evaluation_policy'),'cited-claims-nli-v1');
  const id='faithfulness-ui-'+suffix;
  await page.getByLabel('Agent 名称',{exact:true}).fill('合成检索助理 '+mode);await page.getByLabel('Agent ID',{exact:true}).fill(id);await page.getByLabel('所属部门',{exact:true}).fill('本地合成');await page.getByLabel('Owner',{exact:true}).fill('alice');
  await button(page,'下一步').click();await page.getByLabel('系统提示词',{exact:true}).fill('请简洁回答，只依据给定资料并标注编号引用。');await button(page,'下一步').click();
  await page.getByLabel('目录用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'核验知识库传入版本').click();await page.getByLabel('RAG文档索引',{exact:true}).waitFor();assert.equal(await page.getByLabel('Agent RAG回答方式',{exact:true}).inputValue(),'generative');assert.equal(await page.getByLabel('Agent RAG事实评测策略',{exact:true}).inputValue(),'faithfulness');assert.equal(await page.getByLabel('Agent RAG模型来源',{exact:true}).inputValue(),'pretrained');assert.equal(await page.getByLabel('Agent RAG检索模式',{exact:true}).inputValue(),mode==='vector'?'vector':'hybrid');assert.equal(await page.getByLabel('Agent RAG启用神经重排',{exact:true}).isChecked(),mode==='rerank');await button(page,'应用所选RAG索引挂载').click();
  await page.getByText('已在表单绑定固定RAG索引并显式关闭工具/Skill；请保存草稿。',{exact:true}).waitFor();await button(page,'下一步').click();await button(page,'保存草稿').click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();mark('mounted-saved',{mode,agent:id});
  await link(page,'前往评测与发布').click();await page.getByLabel('资源发布用户令牌',{exact:true}).fill(tokens.alice);await prepublish(page,id,'1');
  const {runId,pipelineDigest}=await formalRun(page,id,'1',query,mode,filename);mark('formal-run-sources',{mode,runId});
  const reference=await quality(page,id,'1',mode,pipelineDigest);mark('quality-released',{mode,agent:id,reference});releases.push({id,reference,runId,mode});
 }
 const last=releases.at(-1);assert.ok(last);
 const negative=await formalRun(page,last.id,'1','设备的保修政策是什么？请用一句话并引用资料编号回答。','rerank',filename,'unknown');mark('actual-unknown-target-run',{runId:negative.runId});const blockedReference=await quality(page,last.id,'1','rerank',negative.pipelineDigest,false);mark('unknown-report-blocked',{reference:blockedReference});
 await page.goto(profile.url+'/manage/debug?agent='+last.id+'&version=1');await apply(page,tokens.alice);await button(page,'使用发布页 Agent（不创建任务）').click();
 await page.getByLabel('消息',{exact:true}).fill('zzunmatched'+Date.now());await button(page,'登记新 Run（尚未创建）').click();await button(page,'确认执行已登记创建一次').click();await button(page,'预览本人确认收口').waitFor();
 const emptyRun=await page.getByLabel('Run ID',{exact:true}).inputValue();await receipt(page);await readState(page,emptyRun,'completed');
 await page.getByRole('region',{name:'本次问答检索来源',exact:true}).getByText('本次检索无命中，未提供来源片段。',{exact:true}).waitFor();const emptyGeneration=page.getByRole('region',{name:'本次实际生成模型',exact:true});await emptyGeneration.getByText(/无命中，未调用生成/).waitFor();assert.match(await emptyGeneration.innerText(),/实际输入 0 token · 输出 0 token/);mark('no-match',{runId:emptyRun});await page.getByRole('region',{name:'本次问答检索来源',exact:true}).screenshot({path:join(evidence,'shots','faithfulness-no-match.png')});
 await page.goto(profile.url+'/manage/knowledge');await page.getByLabel('RAG用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用知识库身份').click();await page.getByLabel('管理文档ID',{exact:true}).fill(documentId);await button(page,'读取本人文档授权').click();await page.getByLabel('文档启用',{exact:true}).uncheck();await button(page,'保存文档授权').click();await page.getByRole('status').filter({hasText:'文档授权已更新'}).waitFor();mark('revoked');
 await page.goto(profile.url+'/manage/debug?agent='+last.id+'&version=1');await apply(page,tokens.alice);await page.getByLabel('Run ID',{exact:true}).fill(last.runId);await button(page,'读取 Run 与待办卡片').click();await page.getByRole('alert').first().waitFor();assert.equal(await page.getByRole('region',{name:'本次问答检索来源',exact:true}).count(),0);mark('revoked-old-run-denied');
 for(const released of releases){
  await page.goto(profile.url+'/manage/releases?agent='+released.id+'&version=1&quality_ref='+encodeURIComponent(released.reference));await page.getByRole('heading',{name:new RegExp('^'+released.id+'@1 · published$')}).waitFor();await button(page,'只读重算评测结果').click();
  const gate=page.getByRole('heading',{name:/^当前策略重算 · /});await gate.waitFor();assert.doesNotMatch(await gate.innerText(),/passed$/);assert.equal(await button(page,'检查并调整灰度').isDisabled(),true);mark('revoked-report-blocked',{mode:released.mode});await gate.scrollIntoViewIfNeeded();await picture(page,'faithfulness-'+released.mode+'-revoked-report');
 }
}));
