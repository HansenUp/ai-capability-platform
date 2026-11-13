/** Generic, once-only UI save of an independently approved original proposal.
 * No planning, template application, debug execution, quality or publication.
 */
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile,writeFile,mkdir,open,stat} from 'node:fs/promises';
import {dirname,join,isAbsolute} from 'node:path';
import {createHash} from 'node:crypto';

const sha=bytes=>createHash('sha256').update(bytes).digest('hex');
const full4=value=>Object.fromEntries(['system_prompt','model_alias','harness','config'].map(key=>[key,value[key]]));
const required=name=>{const value=process.env[name];assert.ok(value,`${name} is required`);return value;};
async function absent(path){try{await stat(path);assert.fail('Original save marker already exists; readonly recovery only');}catch(error){if(error.code!=='ENOENT')throw error;}}
async function frozen(path,digest){assert.match(digest,/^[a-f0-9]{64}$/);const bytes=await readFile(path);assert.equal(sha(bytes),digest,'frozen artifact SHA mismatch');return JSON.parse(bytes);}

test('Approved original natural proposal: one human UI save only',{
  skip:process.env.BUILDER_POSTPROPOSAL_SAVE_ONLY_LIVE!=='1',timeout:180000,
},async t=>{
  // Import browser machinery only after explicit execution opt-in; default skip
  // needs no fixture, credentials, browser or live artifact.
  const {browser,profile}=await import('./support.mjs');
  const planSha=required('BUILDER_SAVE_PLAN_SHA256');
  const authoritySha=required('BUILDER_SAVE_AUTHORITY_SHA256');
  const plan=await frozen(required('BUILDER_SAVE_PLAN_FILE'),planSha);
  const authority=await frozen(required('BUILDER_SAVE_AUTHORITY_FILE'),authoritySha);
  assert.equal(plan.pass,true,'independent strict original plan PASS required');
  assert.equal(plan.strict_four_fields,true);
  assert.equal(plan.authority_sha256,authoritySha);
  assert.equal(plan.case_id,authority.case_id);
  assert.equal(plan.fixture_sha256,authority.fixture_sha256);
  const fixtureBytes=await readFile(required('H8_FIXTURE_INFO'));
  assert.equal(sha(fixtureBytes),plan.fixture_sha256);
  assert.equal(plan.receipts.length,1,'only one original START receipt permitted');
  assert.equal(plan.receipts[0].status,200);
  const receipt=plan.receipts[0].body,turn=receipt.turn,expected=authority.expected_four_fields;
  assert.equal(receipt.protocol,'builder-conversation-start-v1');
  assert.equal(turn.state,'completed');assert.equal(turn.result.decision,'propose');
  assert.deepEqual(Object.keys(expected).sort(),['config','harness','model_alias','system_prompt']);
  assert.deepEqual(turn.result.draft,expected);
  const sid=receipt.session_id,agent=receipt.agent_id,version=receipt.version,actionId=turn.result.proposal_action_id;
  for(const value of [sid,agent,version,actionId,turn.id])assert.ok(typeof value==='string'&&value.length);
  assert.equal(receipt.tenant_id,authority.tenant_id);assert.equal(authority.subject,'human:'+receipt.user_id);
  assert.equal(plan.original_request_id,plan.original_request.request_id);
  assert.equal(plan.original_request.planning_mode,'managed-runtime-v1');
  const processReceipt=plan.managed_process;
  assert.equal(processReceipt.status,200);
  const process=processReceipt.body;
  assert.equal(process.protocol,'builder-managed-process-v1');assert.equal(process.phase,'terminal');
  assert.equal(process.turn_state,'completed');assert.equal(process.complete,true);
  for(const [key,value] of Object.entries({tenant_id:receipt.tenant_id,user_id:receipt.user_id,session_id:sid,agent_id:agent,version,turn_id:turn.id,startup_request_id:plan.original_request_id}))assert.equal(process.scope[key],value);
  assert.equal(process.outcome.proposal_action_id,actionId);assert.equal(process.outcome.decision,'propose');
  const runtime=process.managed_run,evidence=turn.result.evidence;
  assert.equal(runtime.state,'completed');assert.equal(runtime.version,required('BUILDER_SAVE_MANAGED_VERSION'));
  assert.equal(evidence.planning_policy,required('BUILDER_SAVE_PLANNING_POLICY'));
  assert.equal(evidence.run_id,runtime.run_id);assert.equal(evidence.definition_digest,runtime.definition_digest);
  assert.equal(evidence.tenant_id,receipt.tenant_id);assert.equal(evidence.subject,authority.subject);
  assert.equal(evidence.fresh_inference,true);assert.equal(evidence.postprocessing_repair,false);assert.equal(evidence.executes_actions,false);
  const role=required('BUILDER_SAVE_OPERATOR_ROLE');assert.ok(['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(role));
  const operator={tenant:receipt.tenant_id,user:receipt.user_id,role};
  const out=required('H8_BUILDER_EVIDENCE'),marker=required('BUILDER_SAVE_ONCE_MARKER');
  assert.ok(isAbsolute(marker),'global original-case save marker must be absolute');
  await absent(marker);await mkdir(out,{recursive:true});
  const record={protocol:'builder-postproposal-save-only-receipt-v1',case_id:plan.case_id,session_id:sid,agent_id:agent,version,turn_id:turn.id,action_id:actionId,run_id:runtime.run_id,definition_digest:runtime.definition_digest,original_plan_sha256:planSha,authority_sha256:authoritySha,fixture_sha256:plan.fixture_sha256,started_at:new Date().toISOString(),confirm_dispatch_count:0,writes:[],stages:[],pass:false};
  const save=async()=>{const bytes=Buffer.from(JSON.stringify(record,null,2)+'\n');const file=join(out,'save-live.json');await writeFile(file,bytes);assert.equal(sha(await readFile(file)),sha(bytes));};
  const stage=async value=>{record.stages.push(value);await save();};
  const tokens=JSON.parse(await readFile(profile.tokens,'utf8')),credential=tokens[receipt.user_id];
  assert.ok(typeof credential==='string'&&credential.length,'current fixture user token required');
  const engine=await browser();t.after(()=>engine.close());
  const context=await engine.newContext({viewport:{width:1440,height:960},serviceWorkers:'block'});t.after(()=>context.close());
  await context.addInitScript(op=>localStorage.setItem('console.operator',JSON.stringify(op)),operator);
  const page=await context.newPage();page.setDefaultTimeout(15000);
  const confirmPath='/console/builder/sessions/'+sid+'/actions/'+actionId+'/confirm';
  let armed=false,originalDigest;
  await page.route('**/*',async route=>{
    const request=route.request(),method=request.method(),path=new URL(request.url()).pathname;
    if(method==='GET'||method==='HEAD')return route.continue();
    let allowed=armed&&new URL(request.url()).origin===new URL(profile.url).origin&&method==='POST'&&path===confirmPath&&record.confirm_dispatch_count===0;
    let body;
    try{body=request.postDataJSON();assert.deepEqual(body,{payload_digest:originalDigest});}catch{allowed=false;}
    record.writes.push({method,path,allowed,body:allowed?body:undefined});
    if(allowed)record.confirm_dispatch_count++;
    await save();
    return allowed?route.continue():route.abort();
  });
  const headers={'X-Console-User':operator.user,'X-Console-Tenant':operator.tenant,'X-Console-Role':operator.role,'X-AI-User-Token':credential};
  async function get(path){const response=await page.request.get(profile.url+'/console'+path,{headers});assert.equal(response.status(),200,'owned readonly GET failed');return response.json();}
  async function currentIdentity(){assert.deepEqual(await page.evaluate(()=>JSON.parse(localStorage.getItem('console.operator'))),operator);}
  try{
    const before=await get('/builder/sessions/'+sid);
    assert.equal(before.session.agent_id,agent);assert.equal(before.session.version,version);
    assert.equal(before.session.pending_action_id,actionId);
    const action=before.actions.find(value=>value.id===actionId);assert.ok(action);assert.equal(action.state,'pending');
    assert.ok(Date.parse(action.expires_at)>Date.now(),'original proposal expired');
    assert.deepEqual(action.payload.call.arguments,expected);
    assert.equal(action.payload.call.agent_id,agent);assert.equal(action.payload.call.version,version);
    assert.equal(action.payload.tenant_id,operator.tenant);assert.equal(action.payload.user_id,operator.user);
    assert.equal(action.payload.call.expected_revision,before.baseline?.revision??0);
    const history=await get('/builder/sessions/'+sid+'/conversation');
    const current=history.turns.find(value=>value.id===turn.id);assert.ok(current);
    assert.equal(current.state,'completed');assert.equal(current.result.decision,'propose');
    assert.equal(current.result.proposal_action_id,actionId);assert.deepEqual(current.result.draft,expected);
    assert.ok(!history.turns.some(value=>['planning','unknown'].includes(value.state)),'unresolved planning blocks save');
    originalDigest=action.payload_digest;assert.match(originalDigest,/^[a-f0-9]{64}$/);
    record.original_action={id:actionId,payload_digest:originalDigest,expected_agent_revision:action.payload.call.expected_revision,session_revision:before.session.revision};
    await page.goto(profile.url+'/manage/builder-assistant?session='+encodeURIComponent(sid));
    await page.getByRole('heading',{name:agent+' · '+version,exact:true}).waitFor();await currentIdentity();
    const panel=page.getByRole('region',{name:'待确认差异',exact:true});
    await panel.getByText('查看完整待确认配置',{exact:true}).click();
    assert.deepEqual(JSON.parse(await panel.locator(':scope > details > pre').innerText()),expected);
    // Fresh current-state read immediately before marker+one human UI confirm.
    const fresh=await get('/builder/sessions/'+sid);
    assert.equal(fresh.session.pending_action_id,actionId);assert.equal(fresh.session.revision,before.session.revision);
    const freshAction=fresh.actions.find(value=>value.id===actionId);
    assert.equal(freshAction.state,'pending');assert.equal(freshAction.payload_digest,originalDigest);
    assert.deepEqual(freshAction.payload.call.arguments,expected);await currentIdentity();
    await stage('original-action-id-digest-revision-persisted-before-confirm');
    await mkdir(dirname(marker),{recursive:true});const lock=await open(marker,'wx',0o600);
    try{await lock.writeFile(JSON.stringify({case_id:plan.case_id,session_id:sid,agent_id:agent,version,action_id:actionId,payload_digest:originalDigest,plan_sha256:planSha,authority_sha256:authoritySha,fixture_sha256:plan.fixture_sha256,created_at:new Date().toISOString(),scope:'one original UI confirm only; unknown requires readonly recovery, no retry'})+'\n');}finally{await lock.close();}
    await page.getByLabel('本次保存资源令牌',{exact:true}).fill(credential);armed=true;
    const responsePromise=page.waitForResponse(response=>new URL(response.url()).pathname===confirmPath&&response.request().method()==='POST',{timeout:120000});
    await page.getByRole('button',{name:'确认保存草稿',exact:true}).click();
    let response;
    try{response=await responsePromise;}catch(error){record.confirm_outcome='UNKNOWN';await stage('original-confirm-unknown-no-reconfirm');throw error;}
    record.confirm_status=response.status();await stage('original-confirm-status-received');
    let timer;
    try{record.confirm_receipt=JSON.parse(await Promise.race([response.text(),new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('response_body_unavailable_after_5s')),5000);})]));}
    finally{clearTimeout(timer);await save();}
    assert.equal(response.status(),200,'original save rejected/unknown: no retry or debug');
    assert.equal(record.confirm_receipt.action.id,actionId);assert.equal(record.confirm_receipt.action.state,'completed');
    await page.getByLabel('实际保存结果',{exact:true}).waitFor();await currentIdentity();
    const after=await get('/builder/sessions/'+sid);
    assert.equal(after.session.agent_id,agent);assert.equal(after.session.version,version);assert.equal(after.session.pending_action_id,null);
    assert.equal(after.session.revision,before.session.revision+1);
    const saved=(await get('/agents')).find(value=>value.agent_id===agent&&value.version===version);assert.ok(saved);
    assert.equal(saved.status,'draft');assert.equal(saved.revision,action.payload.call.expected_revision+1);
    assert.deepEqual(full4(saved),expected);assert.deepEqual(full4(after.baseline),expected);
    const finalAction=after.actions.find(value=>value.id===actionId);assert.equal(finalAction.state,'completed');
    assert.equal(record.confirm_dispatch_count,1);assert.ok(record.writes.every(value=>value.allowed));
    record.saved={agent_id:agent,version,status:saved.status,revision:saved.revision,four_fields:full4(saved)};
    record.pass=true;await stage('original-human-ui-save-authoritatively-verified-no-debug');
  }catch(error){record.error=error.message;record.recovery='Read original session/action only; do not repeat confirm or create a new proposal';throw error;}
  finally{record.ended_at=new Date().toISOString();await save();}
});
