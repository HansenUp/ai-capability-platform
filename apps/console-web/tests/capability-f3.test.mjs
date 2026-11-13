/**
 * F3 前端 adapter 与纯函数（capability-f3.ts）：判据反例锚点。
 * - 形状校验：diff/快照/回执/审计行不合法即 failed（不采用、不编造）
 * - 三态：404/405/501=unavailable（如实"未接"）；其他非 2xx=failed；2xx=ok
 * - 试跑守卫：写级必须声明 dry_run 且能力声明 supports_dry_run
 * - schemaFormFields：不猜类型、不造默认值
 */
import assert from "node:assert/strict";
import test from "node:test";
import {createRequire} from "node:module";
import {moduleUrl} from "./support/compile-query-modules.mjs";

const require = createRequire(import.meta.url);
const f3 = await import(moduleUrl(new URL("../src/capability-f3.ts", import.meta.url)));
void require;

const OP = {user: "alice", role: "TENANT_ADMIN", tenant: "test"};

function stubFetch(handler) {
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    calls.push({url: String(url), init});
    return handler(String(url), init);
  };
  return calls;
}

const json = (body, status = 200) => new Response(JSON.stringify(body), {status, headers: {"content-type": "application/json"}});

test("diff 三分类形状校验：合法解析，非法即 failed", async () => {
  const diff = f3.parseSchemaDiff({
    added: [{name: "t.new", schema: {type: "object"}}],
    changed: [{name: "t.old", changes: [{param: "q", kind: "type_changed", old: "string", new: "integer"}]}],
    removed: [{name: "t.gone", schema: {}}],
    baseline_empty: false,
  });
  assert.equal(diff.added.length, 1);
  assert.equal(diff.changed[0].changes[0].kind, "type_changed");
  assert.equal(f3.diffSummary(diff), "新增 1 / 变更 1 / 删除 1");
  assert.throws(() => f3.parseSchemaDiff({added: "nope", changed: [], removed: [], baseline_empty: false}));
  assert.throws(() => f3.parseSchemaDiff({added: [], changed: [{name: "x"}], removed: [], baseline_empty: false}));
  // 首次同步摘要如实标注
  assert.equal(f3.diffSummary({added: [], changed: [], removed: [], baseline_empty: true}), "首次同步（基线为空）");
});

test("快照行校验：摘要须为 64 位 hex、状态受限", async () => {
  const base = {
    id: "s1", connector: "c", connector_version: "1", base_manifest_hash: null, tools: [{name: "t"}],
    tools_digest: "a".repeat(64), diff: {added: [], changed: [], removed: [], baseline_empty: true},
    status: "pending", created_at: 1.5, reviewed_at: null, reviewed_by: null, review_note: null,
  };
  assert.equal(f3.parseSchemaSyncRecord(base).status, "pending");
  assert.throws(() => f3.parseSchemaSyncRecord({...base, tools_digest: "xyz"}));
  assert.throws(() => f3.parseSchemaSyncRecord({...base, status: "weird"}));
});

test("试跑回执与审计行：字段不全即 failed；error_code 如实保留", async () => {
  const out = f3.parseInvokeTestOutcome({
    ok: false, status_code: 409, output: {e: 1}, preview: {e: 1}, duration_ms: 2.5,
    test_invocation: true, audit_id: "a1", capability_id: "cap.x",
  });
  assert.equal(out.ok, false);
  assert.equal(out.test_invocation, true);
  const audit = f3.parseInvokeTestRecord({
    id: "a1", capability_id: "cap.x", tool: "t", actor: "human:alice", operator: "alice",
    risk_level: "write_low", dry_run_declared: true, status_code: 409, ok: false,
    duration_ms: 0, output_digest: null, error_code: "write_dry_run_required", created_at: 2,
  });
  assert.equal(audit.error_code, "write_dry_run_required");
  assert.throws(() => f3.parseInvokeTestOutcome({ok: true}));
  assert.throws(() => f3.parseInvokeTestRecord({id: "a1", risk_level: "nope"}));
});

test("沙箱回执：instructional 必须 executable=false 且 s9 未触碰", async () => {
  const out = f3.parseSandboxRunOutcome({
    audit_id: "s1", name: "demo", version: "1.0.0", mode: "instructional", executable: false,
    output: {executable: false, reason: "package has no scripts/*.py"}, exit_code: null, timed_out: false,
    duration_ms: 0, sandbox_level: "process-isolated", network_isolated: true, s9_state_touched: false,
    skill_md_excerpt: "# demo", sample_cases: [{id: "c1", input: "hi"}],
  });
  assert.equal(out.executable, false);
  assert.equal(out.s9_state_touched, false);
  assert.throws(() => f3.parseSandboxRunOutcome({audit_id: "s1", mode: "code"}));
});

test("三态：404/405/501=unavailable；500=failed；200=ok", async () => {
  for (const status of [404, 405, 501]) {
    stubFetch(() => json({detail: "not forwarded"}, status));
    const read = await f3.fetchSchemaSyncs("c", OP);
    assert.equal(read.kind, "unavailable", "status " + status);
    assert.match(read.message, /未接/);
  }
  stubFetch(() => json({detail: "boom"}, 500));
  assert.equal((await f3.fetchSchemaSyncs("c", OP)).kind, "failed");
  stubFetch(() => json([{id: "s1", connector: "c", connector_version: "1", base_manifest_hash: null, tools: [],
    tools_digest: "b".repeat(64), diff: {added: [], changed: [], removed: [], baseline_empty: true},
    status: "confirmed", created_at: 1, reviewed_at: 2, reviewed_by: "bob", review_note: null}]));
  const ok = await f3.fetchSchemaSyncs("c", OP);
  assert.equal(ok.kind, "ok");
  assert.equal(ok.value[0].reviewed_by, "bob");
});

test("网络失败=failed（不自动重试、不采用旧结果）", async () => {
  let attempts = 0;
  stubFetch(() => { attempts += 1; throw new Error("network down"); });
  const read = await f3.fetchInvokeTests("cap.x", OP);
  assert.equal(read.kind, "failed");
  assert.equal(attempts, 1);
});

test("测试台：无终端用户令牌不发起任何请求", async () => {
  const calls = stubFetch(() => json({}));
  const read = await f3.runInvokeTest("cap.x", {}, false, OP, "");
  assert.equal(read.kind, "failed");
  assert.equal(calls.length, 0);
});

test("测试台：真实发起时带终端用户令牌与 dry_run 声明", async () => {
  const calls = stubFetch(() => json({ok: true, status_code: 200, output: {r: 1}, preview: {r: 1},
    duration_ms: 3, test_invocation: true, audit_id: "a1", capability_id: "cap.x"}));
  const read = await f3.runInvokeTest("cap.x", {q: "x"}, true, OP, "user-token-abc");
  assert.equal(read.kind, "ok");
  const [call] = calls;
  assert.match(call.url, /\/console\/capabilities\/cap\.x\/invoke-test$/);
  assert.equal(call.init.headers["X-AI-User-Token"], "user-token-abc");
  assert.deepEqual(JSON.parse(call.init.body), {arguments: {q: "x"}, dry_run_declared: true});
});

test("试跑守卫：写级未声明 dry_run / 能力未声明支持 → 不可发起", async () => {
  assert.deepEqual(f3.invokeGate({risk_level: "read", supports_dry_run: false}, false), {allowed: true});
  const noDry = f3.invokeGate({risk_level: "write_low", supports_dry_run: false}, true);
  assert.equal(noDry.allowed, false);
  assert.match(noDry.reason, /supports_dry_run/);
  const undeclared = f3.invokeGate({risk_level: "write_high", supports_dry_run: true}, false);
  assert.equal(undeclared.allowed, false);
  assert.match(undeclared.reason, /dry_run/);
  assert.deepEqual(f3.invokeGate({risk_level: "write_high", supports_dry_run: true}, true), {allowed: true});
});

test("schemaFormFields：不猜类型、不造默认值、非 object 返回空", async () => {
  assert.deepEqual(f3.schemaFormFields({type: "string"}), []);
  assert.deepEqual(f3.schemaFormFields({}), []);
  const fields = f3.schemaFormFields({
    type: "object",
    required: ["q"],
    properties: {q: {type: "string", description: "关键字"}, n: {description: "无类型"}, d: {type: "integer", default: 5}},
  });
  assert.equal(fields.length, 3);
  const q = fields.find(f => f.name === "q");
  assert.equal(q.type, "string");
  assert.equal(q.required, true);
  assert.equal(fields.find(f => f.name === "n").type, "unknown");
  assert.equal(fields.find(f => f.name === "d").hasDefault, true);
  assert.equal(q.hasDefault, false);
});

test("评审转发：confirm/reject 与 expected_sync_id 原样送出，回执含更新清单", async () => {
  const calls = stubFetch(() => json({sync: {id: "s1", connector: "c", connector_version: "1", base_manifest_hash: null,
    tools: [], tools_digest: "c".repeat(64), diff: {added: [], changed: [], removed: [], baseline_empty: false},
    status: "confirmed", created_at: 1, reviewed_at: 2, reviewed_by: "alice", review_note: "ok"},
    updated_capability_ids: ["cap.a"]}));
  const read = await f3.reviewSchemaSync("c", "confirm", "s1", "ok", OP);
  assert.equal(read.kind, "ok");
  assert.deepEqual(read.value.updated_capability_ids, ["cap.a"]);
  assert.deepEqual(JSON.parse(calls[0].init.body), {decision: "confirm", expected_sync_id: "s1", note: "ok"});
});
