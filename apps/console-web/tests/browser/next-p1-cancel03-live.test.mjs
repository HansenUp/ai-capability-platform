/** Staged only. Root grant + fresh owned-native witness required; never owner secret in browser. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile,writeFile,mkdir,open} from 'node:fs/promises';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {browser,profile} from './support.mjs';
const sha=b=>createHash('sha256').update(b).digest('hex');
const DIR='docs/staging/builder-cancelled-stop-20261109/c';
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const load=async p=>JSON.parse(await readFile(p,'utf8'));
test('CANCEL03 one original native request→explicit cancelled-Run stop recovery; staged only',{
 skip:process.env.BUILDER_CANCEL03_LIVE!=='1',timeout:2100000,
},async t=>{
 const fixtureBytes=await readFile(process.env.H8_FIXTURE_INFO),fixtureSha=sha(fixtureBytes);
 const inputBytes=await readFile(join(DIR,'CANCEL03-input-private-root-c.json'));
 const oracleBytes=await readFile(join(DIR,'CANCEL03-expected-private-root-c.json'));
 assert.equal(sha(inputBytes),'8b27673d64363b133f0b9dd16502a7f2e6a465a19b5db5be866bf7e907a1a7ff');
 assert.equal(sha(oracleBytes),'3b5c5dde4835dea7d5ece3362fc13ea295bcc8a5d311dde4299923827bf957a0');
 const input=JSON.parse(inputBytes),grant=await load(process.env.BUILDER_CANCEL03_ROOT_GRANT);
 assert.equal(grant.case_id,'P1-CANCEL03');assert.equal(grant.fixture_sha256,fixtureSha);
 assert.equal(grant.input_sha256,sha(inputBytes));assert.equal(grant.original_start_authorized,true);
 const out=process.env.H8_BUILDER_EVIDENCE;assert.ok(out&&out.startsWith('/'));await mkdir(out,{recursive:true});
 const record={case_id:input.case_id,fixture_sha256:fixtureSha,input_sha256:sha(inputBytes),writes:[],stages:[],physical_stop:'PENDING_INDEPENDENT_OWNER_REVIEW'};
 const persist=()=>writeFile(join(out,'live.json'),JSON.stringify(record,null,2)+'\n');
 const engine=await browser();t.after(()=>engine.close());
 const context=await engine.newContext({viewport:{width:1440,height:960}});t.after(()=>context.close());
 await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',tenant:'default',role:'ADMIN'})));
 const page=await context.newPage();page.setDefaultTimeout(30000);
 const token=(await load(profile.tokens)).alice;
 let original=null,scope=null,anchor=null;const counts={start:0,cancel:0,recovery:0};
 await page.route('**/*',route=>{
  const request=route.request(),url=new URL(request.url());
  if(!['POST','PUT','PATCH','DELETE'].includes(request.method()))return route.continue();
  const path=url.pathname;let allowed=false,kind='forbidden';
  if(path==='/console/builder/conversation-starts'&&request.method()==='POST'&&counts.start===0){
   const b=request.postDataJSON();allowed=b.message===input.message&&b.planning_mode==='managed-runtime-v1';
   if(allowed){original=b;counts.start++;kind='start';}
  }else if(original&&path==='/console/builder/conversation-starts/'+original.request_id+'/cancel'&&request.method()==='POST'&&counts.cancel===0){allowed=request.postData()===null||request.postData()==='';if(allowed){counts.cancel++;kind='cancel';}}
  else if(anchor&&path==='/console/builder/sessions/'+scope.session_id+'/conversation/'+scope.turn_id+'/stop-recovery'&&request.method()==='POST'&&counts.recovery===0){
   const b=request.postDataJSON();allowed=Object.keys(b).sort().join(',')==='basis_digest,confirmed,definition_digest,run_id'&&b.confirmed===true&&b.run_id===anchor.run_id&&b.definition_digest===anchor.definition_digest&&b.basis_digest===anchor.basis_digest;
   if(allowed){counts.recovery++;kind='recovery';}
  }
  record.writes.push({method:request.method(),path,kind,allowed});
  return allowed?route.continue():route.abort();
 });
 const btn=name=>page.getByRole('button',{name,exact:true});
 async function waitOwner(phase,timeout){
  const until=Date.now()+timeout;
  while(Date.now()<until){
   let v;try{v=await load(process.env.BUILDER_CANCEL03_SAFE_GATE_FILE);}catch(e){if(e.code!=='ENOENT')throw e;}
   if(v?.phase===phase){
    assert.equal(v.fixture_sha256,fixtureSha);assert.equal(v.request_id,original.request_id);
    assert.equal(v.session_id,scope.session_id);assert.equal(v.turn_id,scope.turn_id);
    assert.equal(v.run_id,scope.run_id);assert.equal(v.definition_digest,scope.definition_digest);
    assert.equal(v.owner_cli_witness_verified,true);assert.equal(v.single_active_run_verified,true);
    if(phase==='armed'){assert.ok(Date.now()-v.witness_at_ms>=0&&Date.now()-v.witness_at_ms<=5000);assert.ok(v.expires_at_ms>Date.now());}
    else assert.equal(v.original_cancel_delivered,false);
    return v;
   }
   await sleep(100);
  }
  throw new Error('Owned native gate not proven before deadline; stop without cancellation replay');
 }
 try{
  await page.goto(profile.url+'/manage/builder-assistant');
  await page.getByRole('checkbox',{name:'使用受管工具循环（实验模式，尚未准出）',exact:true}).check();
  await page.getByLabel('想创建什么 Agent',{exact:true}).fill(input.message);
  await page.getByLabel('本次直接搭建用户令牌',{exact:true}).fill(token);
  const lock=await open(join(DIR,'CANCEL03-original-start-marker.json'),'wx');await lock.writeFile(JSON.stringify({case_id:input.case_id,fixture_sha256:fixtureSha,input_sha256:sha(inputBytes)})+'\n');await lock.close();
  const startWait=page.waitForRequest(r=>new URL(r.url()).pathname==='/console/builder/conversation-starts'&&r.method()==='POST');
  await btn('描述需求并开始搭建').click();await startWait;record.request_id=original.request_id;await persist();
  await page.getByRole('checkbox',{name:'本次持续只读更新至终态，最长90秒',exact:true}).uncheck();
  const registrationDeadline=Date.now()+90000;record.registration_reads=[];let pinnedRegistration=null;
  for(let n=0;n<120&&!scope&&Date.now()<registrationDeadline;n++){
   await page.getByLabel('本次工具过程用户令牌',{exact:true}).fill(token);
   const response=page.waitForResponse(r=>new URL(r.url()).pathname.includes('/managed-events')&&r.request().method()==='GET',{timeout:Math.min(20000,Math.max(1,registrationDeadline-Date.now()))});
   await btn('读取原请求工具过程').click();const raw=await (await response).json();
   assert.equal(raw.protocol,'builder-managed-process-v1');
   assert.equal(raw.scope.request_id,original.request_id);assert.equal(raw.scope.tenant_id,'default');assert.equal(raw.scope.user_id,'alice');
   if(raw.scope?.turn_id&&raw.managed_run){
    const binding={session_id:raw.scope.session_id,turn_id:raw.scope.turn_id,request_id:raw.scope.request_id,turn_request_id:raw.scope.turn_request_id,startup_request_id:raw.scope.startup_request_id,target_agent_id:raw.scope.agent_id,target_version:raw.scope.version,run_id:raw.managed_run.run_id,definition_digest:raw.managed_run.definition_digest,managed_agent_id:raw.managed_run.agent_id,managed_version:raw.managed_run.version};
    for(const [key,value] of Object.entries(binding))assert.ok(typeof value==='string'&&value.length>0,'Original registration binding field absent: '+key);
    if(pinnedRegistration===null){pinnedRegistration=binding;record.first_registration_binding=binding;}
    else if(JSON.stringify(binding)!==JSON.stringify(pinnedRegistration)){
     record.precondition='INCONCLUSIVE_ORIGINAL_REGISTRATION_BINDING_CHANGED';throw new Error('Original Run/session/target/definition binding changed; no cancellation or retry');
    }
   }else if(pinnedRegistration!==null){
    record.precondition='INCONCLUSIVE_ORIGINAL_REGISTRATION_BINDING_LOST';throw new Error('Original registered binding disappeared; no cancellation or retry');
   }
   record.registration_reads.push({phase:raw.phase,turn_state:raw.turn_state,runtime_state:raw.managed_run?.state??null});await persist();
   if(['completed','failed','cancelled'].includes(raw.turn_state??'')||['completed','failed','canceled'].includes(raw.managed_run?.state??'')){
    record.precondition='INCONCLUSIVE_TERMINAL_BEFORE_NATIVE_GATE';throw new Error('Original request ended before native gate; no cancellation or retry');
   }
   if(raw.scope?.turn_id&&raw.managed_run?.state==='working'){
    scope={...raw.scope,run_id:raw.managed_run.run_id,definition_digest:raw.managed_run.definition_digest};
   }else{
    if(raw.managed_run)assert.equal(raw.managed_run.state,'submitted');
    await sleep(1000);
   }
  }
  if(!scope)record.precondition='INCONCLUSIVE_REGISTRATION_DEADLINE_NO_NATIVE_GATE';
  assert.ok(scope,'Original owned Run was never registered as working; no cancellation dispatch');
  await page.getByLabel('本次工具过程用户令牌',{exact:true}).fill(token);await btn('请求停止原受管运行').click();
  await page.getByRole('alertdialog',{name:'停止原受管运行确认',exact:true}).waitFor();
  await writeFile(join(out,'driver-ready.json'),JSON.stringify({case_id:input.case_id,fixture_sha256:fixtureSha,request_id:original.request_id,...scope,phase:'first_cancel_dialog_ready',browser_holds_owner_secret:false},null,2)+'\n');
  const gate=await waitOwner('armed',360000);record.owner_gate={phase:gate.phase,witness_sha256:gate.witness_sha256};
  const firstWait=page.waitForResponse(r=>new URL(r.url()).pathname==='/console/builder/conversation-starts/'+original.request_id+'/cancel'&&r.request().method()==='POST',{timeout:60000});
  await btn('确认停止原请求').click();const first=await firstWait;record.first_cancel_status=first.status();await persist();assert.equal(first.status(),200);
  const firstBody=await first.json();assert.equal(firstBody.turn.state,'cancelled');
  record.first_cancel_turn_state='cancelled';await waitOwner('dropped',30000);
  // Update by original signed process GET. No new START, collect, session injection or proposal.
  await page.getByLabel('本次工具过程用户令牌',{exact:true}).fill(token);const processWait=page.waitForResponse(r=>new URL(r.url()).pathname.includes('/managed-events')&&r.request().method()==='GET');
  await btn('读取原请求工具过程').click();const process=await (await processWait).json();
  assert.equal(process.turn_state,'cancelled');assert.equal(process.managed_run.run_id,scope.run_id);assert.equal(process.managed_run.state,'working');
  // A section with aria-label is a region; all writes remain user clicked.
  const recoveryToken=page.getByLabel('本次原运行核对／停止用户令牌',{exact:true});await recoveryToken.fill(token);
  const previewPath='/console/builder/sessions/'+scope.session_id+'/conversation/'+scope.turn_id+'/stop-recovery';
  const previewWait=page.waitForResponse(r=>new URL(r.url()).pathname===previewPath&&r.request().method()==='GET');
  await btn('只读核对原运行').click();const preview=await (await previewWait).json();
  assert.equal(preview.status,'verified_current_read');assert.equal(preview.eligible,true);assert.equal(preview.runtime_state,'working');
  assert.equal(preview.scope.run_id,scope.run_id);assert.equal(preview.scope.definition_digest,scope.definition_digest);anchor={...scope,basis_digest:preview.basis_digest};
  await recoveryToken.fill(token);await btn('再次请求停止同一原运行').click();
  await page.getByRole('checkbox',{name:'我已核对原运行，明确要求再次停止它。',exact:true}).check();
  const stopWait=page.waitForResponse(r=>new URL(r.url()).pathname===previewPath&&r.request().method()==='POST',{timeout:60000});
  await btn('确认再次停止原运行').click();const stopped=await stopWait;record.recovery_stop_status=stopped.status();await persist();assert.equal(stopped.status(),200);
  let bodyTimer;let stopText;
  try{stopText=await Promise.race([stopped.text(),new Promise((_,reject)=>{bodyTimer=setTimeout(()=>reject(new Error('Stop response body unavailable after5s')),5000);})]);}
  catch(e){record.recovery_stop_body_unavailable=e.message;await persist();throw e;}finally{clearTimeout(bodyTimer);}
  record.recovery_stop_raw_body=stopText;await persist();
  const result=JSON.parse(stopText);assert.equal(result.scope.run_id,scope.run_id);assert.equal(result.scope.definition_digest,scope.definition_digest);assert.equal(result.inference_physically_stopped,false);
  // One explicit fresh-token read establishes current terminal state; HTTP200 alone is insufficient.
  await recoveryToken.fill(token);
  const finalReadWait=page.waitForResponse(r=>new URL(r.url()).pathname===previewPath&&r.request().method()==='GET',{timeout:30000});
  await btn('只读核对原运行').click();const finalRead=await finalReadWait;
  record.final_read_status=finalRead.status();await persist();assert.equal(finalRead.status(),200);
  const terminalRead=await finalRead.json();record.final_read=terminalRead;await persist();
  assert.equal(terminalRead.status,'verified_current_read');assert.equal(terminalRead.runtime_state,'canceled');assert.equal(terminalRead.eligible,false);
  assert.equal(terminalRead.scope.run_id,scope.run_id);assert.equal(terminalRead.scope.definition_digest,scope.definition_digest);
  const recoverySection=page.getByRole('region',{name:'已取消请求的原运行停止恢复',exact:true});
  await recoverySection.getByText('已读取原运行的执行器终态。',{exact:true}).waitFor();
  assert.equal(await btn('再次请求停止同一原运行').count(),0);
  record.current_runtime_terminal_ui='canceled_verified_by_explicit_read';
  record.logical_turn_state='cancelled';record.recovery_result=result;record.original_scope=scope;record.write_counts=counts;
  assert.deepEqual(counts,{start:1,cancel:1,recovery:1});assert.ok(record.writes.every(w=>w.allowed));
  record.ui_dispatch_pass=true;record.final_qualification='PENDING_ROOT_B_RUNTIME_TERMINAL_OWNED_CLI_EXIT_AND_LATE_NO_PROPOSAL_NO_SAVE_REVIEW';
  await page.screenshot({path:join(out,'recovery-1440.png'),fullPage:false});
 }catch(e){record.error=e.message;throw e;}finally{await persist();}
});
