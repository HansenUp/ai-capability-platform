/** Post-debug UI only. Caller supplies independently frozen bindings and oracle.
 * No Agent/session/debug creation, Run execution, ACK, planning or automatic retries.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {join} from 'node:path';

const sha = value => createHash('sha256').update(value).digest('hex');
const uuid = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
async function frozen(name) {
  const path=process.env[name+'_FILE'], digest=process.env[name+'_SHA256'];
  assert.ok(path && /^[a-f0-9]{64}$/.test(digest||''),name+' exact path and SHA required');
  const bytes=await readFile(path);assert.ok(bytes.length<=1048576,name+' bounded artifact');
  assert.equal(sha(bytes),digest,name+' artifact changed');
  return {value:JSON.parse(bytes.toString('utf8')),sha256:digest};
}

test('original completed Run only: capture/freeze/new regression/eligible same-report human10→0',{
  skip:process.env.BUILDER_POSTRUN_QUALITY_LIVE!=='1',timeout:1200000,
},async t=>{
  const debug=await frozen('BUILDER_POSTRUN_DEBUG'), oracle=await frozen('BUILDER_POSTRUN_ORACLE'), frozenPolicy=await frozen('BUILDER_POSTRUN_REFERENCE_POLICY');
  const source=debug.value, expected=oracle.value, policy=frozenPolicy.value;
  const mode=process.env.BUILDER_POSTRUN_QUALITY_PHASE||'register';assert.ok(['register','report-release'].includes(mode));
  const prior=mode==='report-release'?await frozen('BUILDER_POSTRUN_REGISTRATION'):null;
  const terminal=mode==='report-release'?await frozen('BUILDER_POSTRUN_TERMINAL_REVIEW'):null;
  assert.equal(source.protocol,'builder-postrun-debug-pass-v1');assert.equal(source.status,'PASS');
  assert.equal(source.run_state,'completed');assert.equal(source.acknowledged,true);
  assert.match(source.session_id,/^[a-f0-9]{64}$/);assert.match(source.source_run_id,/^run_[a-f0-9]+$/);
  assert.match(source.agent_id,/^[A-Za-z0-9_-]{1,128}$/);assert.match(source.version,/^[A-Za-z0-9_.-]{1,64}$/);
  assert.match(source.subject,/^human:[A-Za-z0-9_.-]+$/);assert.equal(source.role,'ADMIN');assert.ok(source.tenant);
  assert.equal(typeof expected.query,'string');assert.equal(typeof expected.expected_answer,'string');
  assert.equal(sha(expected.query),source.query_sha256);assert.equal(sha(expected.expected_answer),source.answer_sha256);
  assert.equal(policy.protocol,'builder-postrun-reference-policy-v1');assert.ok(policy.policy && typeof policy.policy==='object'&&!Array.isArray(policy.policy));
  if(mode==='report-release'){
    assert.equal(process.env.BUILDER_POSTRUN_REPORT_RELEASE_GRANT,'1','A separate parent report/release grant is required');
    assert.equal(prior.value.phase,'registered-awaiting-parent-review');
    assert.deepEqual(prior.value.source,{session_id:source.session_id,agent_id:source.agent_id,version:source.version,source_run_id:source.source_run_id,tenant:source.tenant,subject:source.subject});
    assert.deepEqual(prior.value.input_artifact_sha256,{debug:debug.sha256,oracle:oracle.sha256,policy:frozenPolicy.sha256});
    assert.equal(terminal.value.protocol,'builder-postrun-terminal-review-v1');
    for(const key of ['agent_id','version','source_run_id','tenant','subject'])assert.equal(terminal.value[key],source[key]);
    assert.equal(terminal.value.regression_id,prior.value.ids.regression_id);assert.equal(terminal.value.status,'COMPLETED');
    assert.equal(terminal.value.compute_active,0);assert.equal(terminal.value.grant,'report-release');
  }
  const {browser,profile}=await import('./support.mjs');
  const user=source.subject.slice(6),tokens=JSON.parse(await readFile(profile.tokens,'utf8'));assert.ok(tokens[user]);
  const dir=process.env.H8_BUILDER_EVIDENCE;assert.ok(dir);await mkdir(dir,{recursive:true});
  const batch=process.env.BUILDER_POSTRUN_BATCH;assert.match(batch||'',/^[A-Za-z0-9_-]{1,80}$/);
  // Exclusive marker blocks a second invocation of this batch after any unknown.
  await writeFile(join(dir,batch+'-'+mode+'-once.json'),JSON.stringify({debug_sha256:debug.sha256,source_run_id:source.source_run_id}),{flag:'wx',mode:0o600});
  const root='/console/builder/sessions/'+source.session_id+'/quality';
  const target='/console/agents/'+encodeURIComponent(source.agent_id)+'/versions/'+encodeURIComponent(source.version);
  const writes=[],receipts=[],stages=[],ids=prior?{...prior.value.ids}:{},counts={},seenIds=new Set();let phase='source',error='';
  const save=()=>writeFile(join(dir,batch+'-'+mode+'-safe.json'),JSON.stringify({scope:'Postrun UI quality only; fixed report policy, not general factual or NL qualification',source:{session_id:source.session_id,agent_id:source.agent_id,version:source.version,source_run_id:source.source_run_id,tenant:source.tenant,subject:source.subject},input_artifact_sha256:{debug:debug.sha256,oracle:oracle.sha256,policy:frozenPolicy.sha256},continuation_artifact_sha256:{registration:prior?.sha256??null,terminal_review:terminal?.sha256??null},ids,phase_mode:mode,phase,stages,writes,receipts,error},null,2),{mode:0o600});
  const engine=await browser(),context=await engine.newContext({viewport:{width:1440,height:960}});
  t.after(async()=>{await context.close();await engine.close();});
  await context.addInitScript(op=>localStorage.setItem('console.operator',JSON.stringify(op)),{user,role:source.role,tenant:source.tenant});
  const page=await context.newPage();page.setDefaultTimeout(45000);
  const button=name=>page.getByRole('button',{name,exact:true}),token=label=>page.getByLabel(label,{exact:true}).fill(tokens[user]);
  function requestId(body,key){assert.match(body.request_id,uuid,key+' UUID');assert.ok(!seenIds.has(body.request_id),'one new UUID per operation');seenIds.add(body.request_id);ids[key+'_request_id']=body.request_id;}
  await page.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url()),path=url.pathname,method=request.method();
    const allowedOrigin=[new URL(profile.url).origin,new URL(profile.runtime).origin].includes(url.origin);
    if(['GET','HEAD'].includes(method)){assert.ok(allowedOrigin,'Only exact isolated loopback fixture origins');await route.continue();return;}
    if(url.origin!==new URL(profile.url).origin||!path.startsWith('/console/')){error='NON_CONSOLE_WRITE_BLOCKED';await save();await route.abort();throw new Error(error);}
    try{
      const body=request.postDataJSON();let kind;
      if(method==='POST'&&path===root+'/captures/preview'&&phase==='preview'){kind='preview';assert.equal(body.run_id,source.source_run_id);assert.deepEqual([...body.fields].sort(),['input','output']);}
      else if(method==='POST'&&path===root+'/captures'&&phase==='capture'){kind='capture';assert.equal(body.run_id,source.source_run_id);assert.equal(body.consent,true);assert.equal(body.preview_digest,ids.preview_digest);requestId(body,kind);}
      else if(method==='POST'&&path===root+'/datasets'&&phase==='dataset'){kind='dataset';assert.deepEqual(body.capture_request_ids,[ids.capture_request_id]);requestId(body,kind);}
      else if(method==='POST'&&path===root+'/datasets/'+ids.dataset_id+'/freeze'&&phase==='freeze'){kind='freeze';requestId(body,kind);}
      else if(method==='POST'&&path===target+'/publish'&&phase==='candidate'){kind='candidate0';assert.equal(body.canary_percent,0);assert.deepEqual(body.canary_allowlist,[source.subject]);assert.equal(body.eval_run_ref,null);}
      else if(method==='POST'&&path===root+'/regressions'&&phase==='regression'){kind='regression';assert.equal(body.dataset_id,ids.dataset_id);assert.equal(body.consent,true);assert.equal(body.expected_config_digest,ids.config_digest);requestId(body,kind);}
      else if(method==='PUT'&&path===target+'/canary'&&['canary10','canary0'].includes(phase)){kind=phase;assert.equal(body.percent,phase==='canary10'?10:0);assert.deepEqual(body.allowlist,[source.subject]);assert.equal(body.eval_run_ref,ids.report_id);}
      assert.ok(kind,'Forbidden mutation outside postrun exact target allowlist');assert.equal(counts[kind]||0,0,'No repeated mutation '+kind);counts[kind]=1;
      assert.equal(request.headers()['x-console-user'],user);assert.equal(request.headers()['x-console-tenant'],source.tenant);
      writes.push({kind,method,path,request_id:body.request_id??null,body_digest:sha(JSON.stringify(body))});await save();await route.continue();
    }catch(e){error='WRITE_ALLOWLIST_REJECTED';await save();await route.abort();throw e;}
  });
  async function receipt(wait,kind){
    const r=await wait;const entry={kind,status:r.status(),body_state:'pending',body_digest:null};receipts.push(entry);await save();
    let timer;
    try{
      const bytes=await Promise.race([r.body(),new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('RECEIPT_BODY_UNKNOWN')),5000);})]);
      assert.ok(bytes.length<=2097152,'Receipt body exceeds safe bound');
      const value=JSON.parse(bytes.toString('utf8'));entry.body_state='parsed';entry.body_digest=sha(bytes);await save();
      assert.ok(r.ok(),kind+' HTTP '+r.status());return value;
    }catch(e){if(entry.body_state==='pending')entry.body_state='unavailable';await save();throw e;}finally{clearTimeout(timer);}
  }
  const waitFor=(method,path,timeout=180000)=>page.waitForResponse(r=>r.request().method()===method&&new URL(r.url()).pathname===path,{timeout});
  const mark=async(name)=>{phase=name;stages.push({name,at:new Date().toISOString()});await save();};
  const release=()=>page.getByLabel('当前会话发布与灰度',{exact:true});
  try{
    await page.goto(profile.url+'/manage/builder-assistant?session='+source.session_id);
    await token('本次会话调试用户令牌');await button('核对会话草稿与本人调试账本').click();
    await page.getByText('本次调试回执已确认收口；Run是否完成以实际权威状态为准。',{exact:true}).waitFor();
    await token('本次固化用户令牌');await button('核对本会话质量来源 Run').click();
    await page.getByText(/已完成 Run · 最后事件序号/).waitFor();
    let regression;
    if(mode==='register'){
    // Existing capture is not replaced or reused as a new case in this driver.
    assert.equal(await page.getByLabel('会话实际固化回执',{exact:true}).count(),0,'Fresh capture required; stop on existing receipt');
    await page.getByRole('checkbox',{name:'同时选择输出作为预期答案',exact:true}).check();
    await mark('preview');await token('本次固化用户令牌');let wait=waitFor('POST',root+'/captures/preview');await button('生成本会话脱敏预览').click();
    const preview=await receipt(wait,'preview');assert.equal(preview.run_id,source.source_run_id);assert.equal(sha(preview.input),sha(expected.query),'Exact original query digest');assert.equal(sha(preview.expected_output),sha(expected.expected_answer),'Exact original answer digest');assert.match(preview.preview_digest,/^[a-f0-9]{64}$/);ids.preview_digest=preview.preview_digest;
    await page.getByLabel('会话脱敏预览',{exact:true}).waitFor();await page.getByRole('checkbox',{name:'我已核对本会话脱敏内容，并明确授权固化此用例',exact:true}).check();
    await mark('capture');await token('本次固化用户令牌');wait=waitFor('POST',root+'/captures');await button('确认固化当前会话用例').click();const captured=await receipt(wait,'capture');assert.equal(captured.source_run_id,source.source_run_id);assert.match(captured.capture_id,uuid);ids.capture_id=captured.capture_id;
    await page.getByLabel('会话实际固化回执',{exact:true}).waitFor();await token('本次回归用户令牌');await button('读取本会话评测上下文').click();
    await page.getByText('已重新授权读取实际数据集与回归上下文；未创建或执行新任务。',{exact:true}).waitFor();
    await mark('dataset');await page.getByLabel('本会话数据集名称',{exact:true}).fill(batch+' '+source.agent_id);await token('本次回归用户令牌');wait=waitFor('POST',root+'/datasets');await button('使用当前用例创建新数据集').click();const dataset=await receipt(wait,'dataset');assert.match(dataset.dataset_id,uuid);assert.deepEqual(dataset.capture_ids,[ids.capture_id]);ids.dataset_id=dataset.dataset_id;
    await page.getByLabel('会话实际数据集',{exact:true}).waitFor();await page.getByRole('checkbox',{name:'我已核对用例，明确冻结当前版本的数据集',exact:true}).check();
    await mark('freeze');await token('本次回归用户令牌');wait=waitFor('POST',root+'/datasets/'+ids.dataset_id+'/freeze');await button('冻结当前会话数据集').click();const frozen=await receipt(wait,'freeze');assert.equal(frozen.dataset_id,ids.dataset_id);assert.equal(frozen.state,'frozen');
    await page.getByText('当前会话发布与灰度',{exact:true}).click();await release().getByRole('button',{name:'清空旧引用并准备0%候选',exact:true}).click();
    await release().getByLabel('灰度白名单（每行或逗号分隔）',{exact:true}).fill(source.subject);assert.equal(await release().getByLabel('灰度比例',{exact:true}).inputValue(),'0');
    await mark('candidate');await release().getByRole('button',{name:'检查并发布',exact:true}).click();wait=waitFor('POST',target+'/publish');await release().getByRole('button',{name:'确认执行上述变更',exact:true}).click();const published=await receipt(wait,'candidate0');assert.equal(published.canary.percent,0);
    await token('本次回归用户令牌');wait=waitFor('GET',root+'/datasets/'+ids.dataset_id+'/compatibility');await button('核对当前版本用例兼容性').click();const compatibility=await receipt(wait,'compatibility');assert.equal(compatibility.compatible,true);assert.match(compatibility.config_digest,/^[a-f0-9]{64}$/);ids.config_digest=compatibility.config_digest;
    await page.getByRole('checkbox',{name:'确认实际执行新的回归；不复用旧批准或旧报告',exact:true}).check();await mark('regression');await token('本次回归用户令牌');wait=waitFor('POST',root+'/regressions',360000);await button('执行本会话新的质量回归').click();regression=await receipt(wait,'regression');assert.match(regression.regression_id,uuid);ids.regression_id=regression.regression_id;
    ids.regression_status_at_registration=regression.status;
    assert.deepEqual(counts,{preview:1,capture:1,dataset:1,freeze:1,candidate0:1,regression:1});
    await mark('registered-awaiting-parent-review');return;
    }else{
      assert.match(ids.capture_id,uuid);assert.match(ids.dataset_id,uuid);assert.match(ids.regression_id,uuid);
      await page.getByLabel('会话实际固化回执',{exact:true}).waitFor();
      const captured=await page.getByLabel('会话实际固化回执',{exact:true}).innerText();assert.ok(captured.includes(ids.capture_id)&&captured.includes(source.source_run_id));
      await token('本次回归用户令牌');await button('读取本会话评测上下文').click();
      await page.getByRole('heading',{name:'实际回归：COMPLETED',exact:true}).waitFor();
      assert.ok((await page.getByLabel('会话实际回归',{exact:true}).innerText()).includes(ids.regression_id));
      await token('本次回归用户令牌');const read=waitFor('GET',root+'/regressions/'+ids.regression_id);await button('只读刷新本次实际回归').click();
      regression=await receipt(read,'regression-fresh-terminal');assert.equal(regression.regression_id,ids.regression_id);assert.equal(regression.status,'COMPLETED');
      await page.getByText('当前会话发布与灰度',{exact:true}).click();
    }
    let wait;
    await mark('report');await token('本次回归用户令牌');wait=waitFor('GET',root+'/regressions/'+ids.regression_id+'/report-applicability');await button('读取本会话真实质量报告').click();const envelope=await receipt(wait,'report');const report=envelope.report;
    assert.equal(report.regression_id,ids.regression_id);assert.equal(report.report_id,'quality:'+ids.regression_id);assert.equal(report.publish_eligible,true);assert.equal(report.selected_count,1);assert.equal(report.passed_count,1);assert.equal(report.binding.agent_id,source.agent_id);assert.equal(report.binding.agent_version,source.version);assert.equal(report.binding.dataset_id,ids.dataset_id);assert.equal(report.binding.config_digest,ids.config_digest);assert.deepEqual(report.policy,policy.policy);ids.report_id=report.report_id;
    await page.getByRole('heading',{name:'当前报告通过发布质量闸门',exact:true}).waitFor();await token('本次发布引用用户令牌');await button('读取当前回归引用（未验证）').click();await page.getByText('已填入当前报告引用，仅是待核验提示；仍需在发布面板重新检查并人工确认。',{exact:true}).waitFor();assert.equal(await release().getByLabel('真实评测引用',{exact:true}).inputValue(),ids.report_id);
    wait=page.waitForResponse(r=>r.request().method()==='GET'&&new URL(r.url()).pathname===target+'/evaluation');await release().getByRole('button',{name:'只读重算评测结果',exact:true}).click();const evaluation=await receipt(wait,'evaluation');assert.equal(evaluation.status,'passed');await release().getByRole('heading',{name:'当前策略重算 · passed',exact:true}).waitFor();
    for(const percent of [10,0]){await mark('canary'+percent);await release().getByLabel('灰度比例',{exact:true}).fill(String(percent));await release().getByRole('button',{name:'检查并调整灰度',exact:true}).click();wait=waitFor('PUT',target+'/canary');await release().getByRole('button',{name:'确认执行上述变更',exact:true}).click();const changed=await receipt(wait,'canary'+percent);assert.equal(changed.canary.percent,percent);assert.equal(changed.eval_run_ref,ids.report_id);await release().getByRole('status').filter({hasText:'操作成功'}).waitFor();
      const read=await page.request.get(profile.url+'/console/agents',{headers:{'X-Console-User':user,'X-Console-Role':source.role,'X-Console-Tenant':source.tenant}});assert.equal(read.status(),200);const row=(await read.json()).find(v=>v.agent_id===source.agent_id&&v.version===source.version);assert.equal(row.status,'published');assert.equal(row.canary.percent,percent);assert.equal(row.eval_run_ref,ids.report_id);
    }
    assert.deepEqual(counts,{canary10:1,canary0:1});await mark('complete');
  }catch(e){error='POSTRUN_STOPPED_WITHOUT_RETRY';await save();throw e;}finally{await save();}
});
