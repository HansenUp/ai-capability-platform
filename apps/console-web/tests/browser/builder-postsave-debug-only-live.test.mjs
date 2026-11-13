/** Explicit original-target UI debug only. No creation, save, planning or quality. */
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile,writeFile,mkdir,open,stat} from 'node:fs/promises';
import {join,dirname,isAbsolute} from 'node:path';
import {createHash} from 'node:crypto';

const sha=b=>createHash('sha256').update(b).digest('hex');
const required=n=>{assert.ok(process.env[n],`${n} required`);return process.env[n];};
const four=v=>Object.fromEntries(['system_prompt','model_alias','harness','config'].map(k=>[k,v[k]]));
async function frozen(path,digest){assert.match(digest,/^[a-f0-9]{64}$/);const b=await readFile(path);assert.equal(sha(b),digest);return JSON.parse(b);}
async function absent(p){try{await stat(p);assert.fail('Original execute marker exists; readonly recovery only');}catch(e){if(e.code!=='ENOENT')throw e;}}

test('Saved original proposal: one UI target debug and original ACK only',{
  skip:process.env.BUILDER_POSTSAVE_DEBUG_ONLY_LIVE!=='1',timeout:480000,
},async t=>{
  const savedSha=required('BUILDER_DEBUG_SAVE_SHA256'),authoritySha=required('BUILDER_DEBUG_AUTHORITY_SHA256'),oracleSha=required('BUILDER_DEBUG_ORACLE_SHA256');
  const saved=await frozen(required('BUILDER_DEBUG_SAVE_FILE'),savedSha);
  const authority=await frozen(required('BUILDER_DEBUG_AUTHORITY_FILE'),authoritySha);
  // Caller-owned, independently frozen adapter, not a guessed case-specific shape:
  // {protocol,case_id,fixture_sha256,authority_sha256,input,expected_response}.
  const oracle=await frozen(required('BUILDER_DEBUG_ORACLE_FILE'),oracleSha);
  assert.equal(saved.protocol,'builder-postproposal-save-only-receipt-v1');assert.equal(saved.pass,true);
  assert.equal(saved.confirm_dispatch_count,1);assert.equal(saved.authority_sha256,authoritySha);
  assert.equal(oracle.protocol,'builder-postsave-debug-oracle-v1');
  assert.equal(oracle.case_id,saved.case_id);assert.equal(authority.case_id,saved.case_id);
  assert.equal(oracle.authority_sha256,authoritySha);
  for(const x of [oracle,authority])assert.equal(x.fixture_sha256,saved.fixture_sha256);
  assert.equal(sha(await readFile(required('H8_FIXTURE_INFO'))),saved.fixture_sha256);
  assert.equal(typeof oracle.input,'string');assert.ok(oracle.input.trim());
  assert.equal(typeof oracle.expected_response,'string');assert.ok(oracle.expected_response.length);
  assert.deepEqual(saved.saved.four_fields,authority.expected_four_fields);
  const sid=saved.session_id,agent=saved.agent_id,version=saved.version;
  for(const x of [sid,agent,version])assert.ok(typeof x==='string'&&x.length);
  assert.equal(saved.saved.agent_id,agent);assert.equal(saved.saved.version,version);assert.equal(saved.saved.status,'draft');
  const role=required('BUILDER_DEBUG_OPERATOR_ROLE');assert.ok(['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(role));
  assert.match(authority.subject,/^human:.+/);
  const op={tenant:authority.tenant_id,user:authority.subject.slice(6),role};
  const marker=required('BUILDER_DEBUG_ONCE_MARKER'),out=required('H8_BUILDER_EVIDENCE');
  assert.ok(isAbsolute(marker));await absent(marker);await absent(marker+'.prepare');await mkdir(out,{recursive:true});
  const record={protocol:'builder-postsave-debug-only-receipt-v1',case_id:saved.case_id,session_id:sid,agent_id:agent,version,fixture_sha256:saved.fixture_sha256,save_sha256:savedSha,authority_sha256:authoritySha,oracle_sha256:oracleSha,input_sha256:sha(oracle.input),expected_response_sha256:sha(oracle.expected_response),writes:[],receipts:[],prepare_dispatch_count:0,execute_dispatch_count:0,ack_dispatch_count:0,pass:false,started_at:new Date().toISOString()};
  async function persist(){const b=Buffer.from(JSON.stringify(record,null,2)+'\n'),p=join(out,'debug-live.json');await writeFile(p,b);assert.equal(sha(await readFile(p)),sha(b));}
  const {browser,profile}=await import('./support.mjs');
  const tokens=JSON.parse(await readFile(profile.tokens,'utf8')),credential=tokens[op.user];assert.ok(typeof credential==='string'&&credential.length);
  const engine=await browser();t.after(()=>engine.close());
  const context=await engine.newContext({viewport:{width:1440,height:960},serviceWorkers:'block'});t.after(()=>context.close());
  await context.addInitScript(x=>localStorage.setItem('console.operator',JSON.stringify(x)),op);
  const page=await context.newPage();page.setDefaultTimeout(15000);
  const root='/console/builder/sessions/'+encodeURIComponent(sid)+'/debug';
  let phase='readonly',source,attempt;
  function scopedAttempt(row){assert.equal(row.protocol,'isolated-draft-debug-v1');assert.equal(row.source_agent,agent);assert.equal(row.source_version,version);assert.equal(row.execution_mode,'local_real');assert.equal(row.formal_run,false);assert.equal(row.snapshot_digest,source.snapshot_digest);assert.match(row.fingerprint,/^[a-f0-9]{64}$/);assert.ok(Number.isInteger(row.revision));return row;}
  const identity=async()=>assert.deepEqual(await page.evaluate(()=>JSON.parse(localStorage.getItem('console.operator'))),op);
  await page.route('**/*',async route=>{
    const r=route.request(),u=new URL(r.url()),method=r.method();if(['GET','HEAD'].includes(method))return route.continue();
    let body,kind,allowed=false;
    try{
      body=r.postDataJSON();assert.equal(u.origin,new URL(profile.url).origin);assert.equal(method,'POST');
      if(phase==='prepare'&&u.pathname===root+'/attempts'){
        kind='prepare';assert.equal(record.prepare_dispatch_count,0);
        assert.match(body.attempt_id,/^[a-f0-9-]{36}$/);assert.deepEqual(body,{attempt_id:body.attempt_id,text:oracle.input,expected_digest:source.snapshot_digest,mock_override:false,execution_mode:'local_real'});
        record.attempt_id=body.attempt_id;record.prepare_request=body;
      }else if(phase==='execute'&&u.pathname===root+'/attempts/'+attempt.attempt_id+'/execute'){
        kind='execute';assert.equal(record.execute_dispatch_count,0);assert.deepEqual(body,{fingerprint:attempt.fingerprint,revision:attempt.revision});
      }else if(phase==='ack'&&u.pathname===root+'/attempts/'+attempt.attempt_id+'/acknowledge'){
        kind='ack';assert.equal(record.ack_dispatch_count,0);assert.deepEqual(body,{fingerprint:attempt.fingerprint,revision:attempt.revision,acknowledge_unknown:false});
      }else throw new Error('write outside original debug scope');
      allowed=true;record[kind+'_dispatch_count']++;
    }catch{allowed=false;}
    record.writes.push({method,path:u.pathname,allowed,kind,body:allowed?body:undefined});
    // Durable original UUID/body before the actual network dispatch.
    await persist();return allowed?route.continue():route.abort();
  });
  const headers={'X-Console-User':op.user,'X-Console-Tenant':op.tenant,'X-Console-Role':op.role,'X-AI-User-Token':credential};
  async function get(path){const r=await page.request.get(profile.url+'/console'+path,{headers});assert.equal(r.status(),200);return r.json();}
  const b=name=>page.getByRole('button',{name,exact:true});
  const token=()=>page.getByLabel('本次会话调试用户令牌',{exact:true}).fill(credential);
  async function confirm(timeout=30000){const modal=page.getByLabel('会话草稿调试操作确认',{exact:true});await modal.getByRole('button',{name:'确认本次会话调试操作',exact:true}).click();await modal.waitFor({state:'hidden',timeout});}
  async function response(p,kind){const r=await p;record.receipts.push({kind,status:r.status()});await persist();let timer;try{const body=JSON.parse(await Promise.race([r.text(),new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('response_body_unknown')),5000);})]));record.receipts.at(-1).body=body;await persist();assert.equal(r.status(),200);return body;}finally{clearTimeout(timer);}}
  function wait(path,timeout=30000){return page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname===path,{timeout});}
  async function currentTarget(){const x=await get('/builder/sessions/'+sid);assert.equal(x.session.agent_id,agent);assert.equal(x.session.version,version);assert.equal(x.session.pending_action_id,null);assert.equal(x.baseline.revision,saved.saved.revision);assert.deepEqual(four(x.baseline),authority.expected_four_fields);return x;}
  try{
    await currentTarget();
    await page.goto(profile.url+'/manage/builder-assistant?session='+encodeURIComponent(sid));await identity();
    await token();await b('核对会话草稿与本人调试账本').click();
    await page.getByText('已核对当前已保存草稿与本人账本，尚未登记或执行。',{exact:true}).waitFor();
    source=await get('/builder/sessions/'+sid+'/debug/source');assert.match(source.snapshot_digest,/^[a-f0-9]{64}$/);assert.equal(source.protocol,'builder-debug-source-v1');assert.equal(source.agent_id,agent);assert.equal(source.version,version);assert.equal(source.attempt_scope,'signed_human_and_target');assert.deepEqual(four(source.snapshot),authority.expected_four_fields);
    record.source=source;await persist();
    await page.getByRole('combobox',{name:/^本次草稿执行模式/}).selectOption('local_real');
    await page.getByLabel('本次会话调试输入',{exact:true}).fill(oracle.input);
    await page.getByRole('checkbox',{name:'确认使用公开合成输入并按当前草稿真实隔离执行',exact:true}).check();
    await currentTarget();await identity();await token();
    await mkdir(dirname(marker),{recursive:true});const registrationLock=await open(marker+'.prepare','wx',0o600);try{await registrationLock.writeFile(JSON.stringify({case_id:saved.case_id,session_id:sid,agent_id:agent,version,save_sha256:savedSha,oracle_sha256:oracleSha,fixture_sha256:saved.fixture_sha256,scope:'one registration; unknown original UUID recovery only'})+'\n');}finally{await registrationLock.close();}
    phase='prepare';const registered=wait(root+'/attempts');await b('登记本次会话草稿调试').click();await confirm();attempt=scopedAttempt(await response(registered,'prepare'));phase='readonly';
    assert.equal(attempt.attempt_id,record.attempt_id);assert.equal(attempt.status,'PREPARED');assert.equal(attempt.acknowledged,false);assert.equal(attempt.snapshot_digest,source.snapshot_digest);
    record.registered_attempt=attempt;await persist();
    await mkdir(dirname(marker),{recursive:true});const f=await open(marker,'wx',0o600);try{await f.writeFile(JSON.stringify({case_id:saved.case_id,session_id:sid,agent_id:agent,version,attempt_id:attempt.attempt_id,fingerprint:attempt.fingerprint,revision:attempt.revision,save_sha256:savedSha,authority_sha256:authoritySha,oracle_sha256:oracleSha,fixture_sha256:saved.fixture_sha256})+'\n');}finally{await f.close();}
    await currentTarget();await identity();await token();phase='execute';
    const executed=wait(root+'/attempts/'+attempt.attempt_id+'/execute',240000);await b('执行此已登记调试一次').click();await confirm(240000);attempt=scopedAttempt(await response(executed,'execute'));phase='readonly';
    assert.equal(attempt.attempt_id,record.attempt_id);assert.equal(attempt.status,'COMMITTED');assert.equal(attempt.result.run_state,'completed');assert.ok(attempt.result.run_id);assert.ok(attempt.result.usage.input_tokens>0&&attempt.result.usage.output_tokens>0);
    record.run_id=attempt.result.run_id;record.actual_response_sha256=sha(attempt.result.text);record.semantic_exact_match=attempt.result.text===oracle.expected_response;await persist();
    // A completed original attempt can be acknowledged even if its semantic oracle fails.
    // This is receipt closure only, never permission to enter quality.
    await identity();await token();phase='ack';const ack=wait(root+'/attempts/'+attempt.attempt_id+'/acknowledge');await b('本人确认本次会话调试回执').click();await confirm();const acknowledged=await response(ack,'ack');phase='readonly';
    scopedAttempt(acknowledged);assert.equal(acknowledged.attempt_id,record.attempt_id);assert.equal(acknowledged.acknowledged,true);assert.equal(acknowledged.result.run_id,record.run_id);
    const original=await get('/builder/sessions/'+sid+'/debug/attempts/'+record.attempt_id);assert.equal(original.acknowledged,true);assert.equal(original.result.run_id,record.run_id);await currentTarget();
    assert.equal(record.prepare_dispatch_count,1);assert.equal(record.execute_dispatch_count,1);assert.equal(record.ack_dispatch_count,1);assert.ok(record.writes.every(x=>x.allowed));
    assert.equal(record.semantic_exact_match,true,'original frozen response mismatch; no repair or quality');record.pass=true;
  }catch(e){record.error=e.message;record.outcome='UNKNOWN_OR_FAILED_NO_RETRY';record.recovery='Only current-authorized GET of original session/attempt; no prepare/execute/ACK replay, save, new session or quality';throw e;}
  finally{phase='readonly';record.ended_at=new Date().toISOString();await persist();}
});
