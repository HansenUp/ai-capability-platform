/** First original incomplete request only. No reply, save, collect or retry. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile, mkdir, open, writeFile } from 'node:fs/promises';
import { dirname, isAbsolute, join } from 'node:path';
import { createHash } from 'node:crypto';
import { browser, profile } from './support.mjs';

const sha = value => createHash('sha256').update(value).digest('hex');
const hash = value => assert.match(value, /^[a-f0-9]{64}$/);
const base = 'docs/evidence/core-next-8h-c-20261109/clarify-text-c02-independent';
async function boundedJson(response) {
  let timer;
  try {
    const text = await Promise.race([response.text(), new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error('Original body unavailable; no retry')), 5000);
    })]);
    assert.ok(Buffer.byteLength(text) <= 2 * 1024 * 1024);
    return JSON.parse(text);
  } finally { clearTimeout(timer); }
}

test('CLARIFY-TEXT-C02 V25 first original START only', {
  timeout: 1950000, skip: process.env.CORE_CLARIFY_V25_FIRST !== '1',
}, async t => {
  const inputBytes = await readFile(join(base, 'input-private.json'));
  const oracleBytes = await readFile(join(base, 'oracle-private.json'));
  assert.equal(sha(inputBytes), 'f8531d9b8a1da91e415dc3249b7f1c38be6f5f1395a977dc4c8d5d1e6f4d80c8');
  assert.equal(sha(oracleBytes), 'f8f725cea862bc36505f40cd55e39d3269d5a7c5984fab6bb8ba6a27449b106a');
  const input = JSON.parse(inputBytes), oracle = JSON.parse(oracleBytes);
  assert.equal(input.case_id, 'CLARIFY-TEXT-C02');
  assert.equal(oracle.first_expected_decision, 'clarify');
  const deploymentBytes = await readFile(process.env.CORE_BUILDER_VERSION_CONTRACT);
  assert.equal(sha(deploymentBytes), process.env.CORE_BUILDER_VERSION_CONTRACT_SHA256);
  const deployment = JSON.parse(deploymentBytes);
  assert.equal(deployment.status, 'FROZEN_PARENT_DEPLOYMENT');
  assert.equal(deployment.managed_version, 'managed-builder-v25');
  assert.equal(deployment.planning_policy, 'builder-managed-staged-decision-v9');
  assert.equal(deployment.evidence_pins.native_protocol, 'builder-staged-native-functions-v9');
  assert.equal(deployment.max_wall_s, 1800);
  hash(deployment.expected_definition_digest); hash(deployment.candidate_sha256);
  const freezeBytes = await readFile(deployment.production_freeze_path);
  assert.equal(sha(freezeBytes), deployment.production_freeze_sha256);
  const sources = JSON.parse(freezeBytes).sources;
  assert.equal(Object.keys(sources).length, deployment.production_source_count);
  for (const [path, digest] of Object.entries(sources)) assert.equal(sha(await readFile(path)), digest, `source drift: ${path}`);
  const authorityBytes = await readFile(process.env.CORE_BUILDER_AUTHORITY);
  assert.equal(sha(authorityBytes), process.env.CORE_BUILDER_AUTHORITY_SHA256);
  const authority = JSON.parse(authorityBytes), metadataBytes = await readFile(process.env.H8_FIXTURE_INFO);
  assert.equal(authority.fixture_sha256, sha(metadataBytes));
  assert.equal(deployment.fixture_sha256, sha(metadataBytes));
  assert.equal(deployment.fixture_url, profile.url);
  assert.equal(authority.tenant_id, 'default'); assert.equal(authority.subject, 'human:alice');
  assert.equal(authority.original_case_sha256, sha(inputBytes));
  assert.equal(authority.original_oracle_sha256, sha(oracleBytes));
  assert.equal(authority.profile.profile_id, 'local-standalone-generation-v1');
  assert.deepEqual(authority.profile.config.tools, []);
  const marker = process.env.CORE_CLARIFY_FIRST_ONCE_MARKER, dir = process.env.H8_BUILDER_EVIDENCE;
  assert.ok(isAbsolute(marker)); assert.ok(isAbsolute(dir));
  await mkdir(dir, { recursive: true, mode: 0o700 });
  await mkdir(dirname(marker), { recursive: true, mode: 0o700 });
  const record = {
    protocol: 'c-clarify-first-original-ui-v1', case_id: input.case_id,
    classification: 'first-request-only-necessary-clarification-awaits-independent-semantic-review',
    input_sha256: sha(inputBytes), oracle_sha256: sha(oracleBytes), fixture_sha256: sha(metadataBytes),
    authority_sha256: sha(authorityBytes), deployment_sha256: sha(deploymentBytes),
    candidate_sha256: deployment.candidate_sha256, writes: [], receipts: [], machine_gates_pass: false,
    semantic_review_required: true, automatic_reply: false, browser_closed: false,
  };
  const persist = () => writeFile(join(dir, 'first-plan-live.json'), JSON.stringify(record, null, 2) + '\n', { mode: 0o600 });
  const lock = await open(marker, 'wx', 0o600);
  await lock.writeFile(JSON.stringify({ ...record, created_at: new Date().toISOString() })); await lock.close();
  await persist();
  const tokens = JSON.parse(await readFile(profile.tokens, 'utf8'));
  const engine = await browser(), context = await engine.newContext({ viewport: { width: 1440, height: 960 } });
  t.after(async () => { try { await context.close(); } finally { await engine.close(); record.browser_closed = true; await persist(); } });
  await context.addInitScript(() => localStorage.setItem('console.operator', JSON.stringify({ user: 'alice', role: 'ADMIN', tenant: 'default' })));
  const page = await context.newPage(); page.setDefaultTimeout(30000);
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD'].includes(request.method())) {
      const allowed = url.origin === new URL(profile.url).origin && request.method() === 'POST'
        && url.pathname === '/console/builder/conversation-starts' && record.writes.length === 0;
      record.writes.push({ method: request.method(), path: url.pathname, allowed });
      if (allowed) {
        const body = request.postDataJSON();
        assert.equal(body.message, input.initial_message); assert.equal(body.planning_mode, 'managed-runtime-v1');
        assert.match(body.request_id, /^[a-f0-9-]{36}$/);
        record.original_request = body; record.original_request_id = body.request_id;
      }
      await persist();
      if (!allowed) return route.abort();
    }
    if (url.origin !== new URL(profile.url).origin) return route.abort();
    return route.continue();
  });
  try {
    await page.goto(profile.url + '/manage/builder-assistant');
    await page.getByRole('checkbox', { name: '使用受管工具循环（实验模式，尚未准出）', exact: true }).check();
    await page.getByLabel('想创建什么 Agent', { exact: true }).fill(input.initial_message);
    await page.getByLabel('本次直接搭建用户令牌', { exact: true }).fill(tokens.alice);
    const waiting = page.waitForResponse(r => new URL(r.url()).origin === new URL(profile.url).origin
      && new URL(r.url()).pathname === '/console/builder/conversation-starts' && r.request().method() === 'POST', { timeout: 1900000 });
    await page.getByRole('button', { name: '描述需求并开始搭建', exact: true }).click();
    const response = await waiting;
    record.receipts.push({ status: response.status() }); await persist();
    record.receipts[0].body = await boundedJson(response); await persist();
    assert.equal(response.status(), 200);
    const body = record.receipts[0].body, turn = body.turn;
    assert.equal(body.request_id, record.original_request_id);
    assert.equal(body.tenant_id, 'default'); assert.equal(body.user_id, 'alice');
    assert.equal(body.state, 'completed'); assert.equal(turn.state, 'completed');
    assert.equal(turn.request_id, 'start-' + record.original_request_id);
    assert.equal(turn.input.message, input.initial_message); assert.equal(turn.input.expected_revision, 0);
    assert.equal(turn.input.planning_mode, 'managed-runtime-v1');
    assert.equal(turn.result.decision, 'clarify'); assert.ok(typeof turn.result.question === 'string' && turn.result.question.trim().length > 0);
    assert.ok(turn.result.draft == null); assert.ok(turn.proposal_action_id == null);
    assert.equal(body.session.id, body.session_id); assert.equal(body.session.agent_id, body.agent_id);
    assert.equal(body.session.version, '1'); assert.ok(Number.isSafeInteger(body.session.revision));
    assert.equal(body.session.pending_action_id, null); assert.equal(turn.input.baseline, null);
    record.original_scope = { session_id: body.session_id, turn_id: turn.id, request_id: turn.request_id,
      agent_id: body.agent_id, version: body.version, session_revision: body.session.revision };
    const evidence = turn.result.evidence;
    assert.equal(evidence.planning_policy, deployment.planning_policy);
    for (const key of deployment.required_evidence_keys) assert.deepEqual(evidence[key], deployment.evidence_pins[key], key);
    for (const key of ['fresh_inference', 'native_grammar_sampling', 'native_protocol_bound', 'raw_mapping_bound',
      'trajectory_bound', 'planner_resource_bound', 'tool_catalog_bound', 'execution_choice_bound']) assert.equal(evidence[key], true, key);
    assert.equal(evidence.definition_digest, deployment.expected_definition_digest);
    assert.equal(evidence.postprocessing_repair, false); assert.equal(evidence.executes_actions, false);
    assert.ok(Number.isSafeInteger(evidence.managed_native_calls) && evidence.managed_native_calls >= 1 && evidence.managed_native_calls <= 8);
    const processResponse = await page.request.get(profile.url + '/console/builder/conversation-starts/'
      + encodeURIComponent(record.original_request_id) + '/managed-events?since_seq=0', {
      headers: { 'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': 'default', 'X-AI-User-Token': tokens.alice }, timeout: 30000,
    });
    record.managed_process = { status: processResponse.status() }; await persist();
    record.managed_process.body = await boundedJson(processResponse); await persist();
    assert.equal(processResponse.status(), 200);
    const process = record.managed_process.body;
    assert.equal(process.scope.session_id, body.session_id); assert.equal(process.scope.request_id, record.original_request_id);
    assert.equal(process.managed_run.run_id, evidence.run_id); assert.equal(process.managed_run.version, deployment.managed_version);
    assert.equal(process.managed_run.definition_digest, deployment.expected_definition_digest);
    assert.equal(process.phase, 'terminal'); assert.equal(record.writes.length, 1);
    const sessionResponse = await page.request.get(profile.url + '/console/builder/sessions/' + encodeURIComponent(body.session_id), {
      headers: { 'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': 'default', 'X-AI-User-Token': tokens.alice }, timeout: 30000,
    });
    record.current_session = { status: sessionResponse.status() }; await persist();
    record.current_session.body = await boundedJson(sessionResponse); await persist();
    assert.equal(sessionResponse.status(), 200);
    const current = record.current_session.body;
    assert.equal(current.session.id, body.session_id); assert.equal(current.session.agent_id, body.agent_id);
    assert.equal(current.session.version, '1'); assert.equal(current.session.revision, body.session.revision);
    assert.equal(current.session.pending_action_id, null); assert.equal(current.baseline, null); assert.deepEqual(current.actions, []);
    record.machine_gates_pass = true;
    record.stop_reason = 'Independent original-question rubric and terminal/no-native review required before any same-session reply; no reply emitted.';
  } catch (error) {
    record.error = String(error); record.alerts = await page.getByRole('alert').allTextContents();
    record.statuses = await page.getByRole('status').allTextContents();
    record.recovery = 'Original request only readonly under separate grant; no retry/reply/collect/cancel/save.';
    throw error;
  } finally { await persist(); }
});
