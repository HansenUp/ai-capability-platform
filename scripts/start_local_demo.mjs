import {readExperienceLinks} from "./experience-links.mjs";
import { preflight } from "./demo-preflight.mjs";
import { cleanupDemo } from "./demo-cleanup.mjs";
import { fileURLToPath } from "node:url";
import { join, resolve } from "node:path";
import { mkdtemp, readFile, writeFile, access, rm, mkdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { setTimeout as sleep } from "node:timers/promises";
const root = resolve(fileURLToPath(new URL("..", import.meta.url)));
if (process.argv.includes("--help")) {
  console.log("隔离演示：node scripts/start_local_demo.mjs [--verify-only] [--preflight-only] [单一模式：--governance-experience | --f10-readonly [--lifetime-seconds=60..1680] | --b3-read | --ticket-readonly | --sales-readonly | --analytics-readonly | --f6-readonly]。PLAYWRIGHT_MODULE指向已有本机入口；S12_DEMO_EVIDENCE可指定证据目录。无自动安装或真实模型调用。");
  process.exit(0);
}
let config;
try {config = await preflight({root, args: process.argv.slice(2), env: process.env});}
catch (error) {console.error(error.message); process.exit(1);}
console.log("DEMO_PREFLIGHT_OK: 本机入口可读；不代表浏览器可启动或功能验收通过");
if (process.argv.includes("--preflight-only")) process.exit(0);
const { createServer } = await import(config.vite);
const { default: vue } = await import(config.vue);
const temporary = await mkdtemp(join(tmpdir(), "ai-platform-demo-")), metadata = join(temporary, "fixture.json");
const f10Readonly = process.argv.includes("--f10-readonly");
const b3Read = process.argv.includes("--b3-read");
const f6Readonly = process.argv.includes("--f6-readonly");
const analyticsReadonly = f10Readonly || f6Readonly || process.argv.includes("--analytics-readonly");
const salesReadonly = process.argv.includes("--sales-readonly");
const ticketReadonly = analyticsReadonly || salesReadonly || b3Read || process.argv.includes("--ticket-readonly");
const evidence = process.env.S12_DEMO_EVIDENCE || join(root, f10Readonly ? `docs/evidence/f10-manual/demo-${Date.now()}` : f6Readonly ? `docs/evidence/f6/local-demo-${Date.now()}` : ticketReadonly ? "docs/evidence/s4/2026-10-27-readonly-demo" : "docs/evidence/s12/2026-10-26-local-demo");
const verifyOnly = process.argv.includes("--verify-only");
const safeEnv = { PATH: process.env.PATH, HOME: process.env.HOME, TMPDIR: temporary, LANG: "en_US.UTF-8", PYTHONUNBUFFERED: "1" };
let fixtureError = null;
function checkInterrupted() {if (interrupted) throw new Error("DEMO_INTERRUPTED: 已取消启动，进入自有资源清理。");}
let server, portal, fixture, tests, info, interrupted = false, fixtureLog = "", base, expiryTimer;
const stop = () => { interrupted = true; tests?.kill("SIGTERM"); };
process.on("SIGINT", stop); process.on("SIGTERM", stop);
try {
  await mkdir(evidence, { recursive: true });
  fixture = spawn(config.python, ["scripts/verify_s12_workbench.py", "--serve", "--browser-info", metadata, "--demo-no-migrations", ...(process.argv.includes("--governance-experience") ? ["--node-control-demo"] : []), ...(ticketReadonly ? ["--ticket-readonly-demo"] : []), ...(b3Read ? ["--b3-read-demo"] : []), ...(analyticsReadonly ? ["--analytics-readonly-demo"] : []), ...(f10Readonly ? ["--order-groups-demo", "--order-daily-demo", "--order-compare-demo", "--order-amount-compare-demo"] : [])],
    { cwd: root, env: safeEnv, stdio: ["ignore", "pipe", "pipe"] });
  fixture.on("error", error => {fixtureError = error.code || "SPAWN_ERROR";});
  fixture.stdout.on("data", value => { fixtureLog += value.toString(); }); fixture.stderr.on("data", value => { fixtureLog += value.toString(); });
  const deadline = Date.now() + 40000;
  while (!info) {
    checkInterrupted();
    if (fixtureError) throw new Error(`DEMO_FIXTURE_START_FAILED: ${fixtureError}`);
    if (fixture.exitCode !== null || Date.now() >= deadline) throw new Error(`Demo fixture not ready: ${fixtureLog}`);
    try { info = JSON.parse(await readFile(metadata, "utf8")); } catch { await sleep(50); }
  }
  console.log("DEMO_PHASE: fixture-ready");
  await sleep(0); checkInterrupted();
  for (const address of [info.runtime, info.console]) if (new URL(address).hostname !== "127.0.0.1") throw new Error("Non-loopback demo refused");
  const tokens = JSON.parse(await readFile(info.tokens, "utf8")), expiresAt = Date.now() + config.lifetimeSeconds * 1000;
  if (f10Readonly) expiryTimer = setTimeout(() => {
    console.log("DEMO_EXPIRED: F10有效期结束，停止本轮服务并清理临时身份。");
    stop();
  }, expiresAt - Date.now());
  const experienceProfile = f10Readonly ? "analytics" : f6Readonly ? "scenarios" : "governance";
  const f10Tools = ["analytics.order_count", "analytics.order_groups", "analytics.order_compare", "analytics.order_amount_compare"];
  let verified = null;
  server = await createServer({ configFile: false, envDir: temporary, cacheDir: join(temporary, "vite-cache"), root: join(root, "apps/console-web"), plugins: [vue(), {
    name: "isolated-demo-information",
    configureServer(vite) {
      vite.middlewares.use(async (request, response, next) => {
        // 到期后的任何新前端/代理请求都失败关闭，清理过程中不继续受理写入。
        if (f10Readonly && Date.now() >= expiresAt) { response.statusCode = 410; response.end("DEMO_EXPIRED"); return; }
        const path = request.url?.split("?")[0];
        if (!["/demo", "/__demo/info"].includes(path)) return next();
        if (request.method !== "GET" || request.headers.host !== new URL(base).host
          || (request.headers.origin && request.headers.origin !== base)) { response.statusCode = 403; response.end(); return; }
        response.setHeader("Cache-Control", "no-store"); response.setHeader("Referrer-Policy", "no-referrer");
        response.setHeader("Content-Type", path === "/demo" ? "text/html; charset=utf-8" : "application/json");
        response.end(path === "/demo" ? await readFile(join(root, f10Readonly ? "scripts/local_demo_f10.html" : ticketReadonly ? "scripts/local_demo_ticket_readonly.html" : "scripts/local_demo.html"), "utf8")
          : f10Readonly ? JSON.stringify({experience_profile: experienceProfile, experience_links: await readExperienceLinks(process.env.S12_EXPERIENCE_LINKS_FILE), scenarios: ["ticket", "sales", "orders"], profile: "f10-readonly-v1", tools: f10Tools, tokens: {alice: tokens.alice, bob: tokens.bob}, expires_at: new Date(expiresAt).toISOString(), portal: info.portal, verified})
          : JSON.stringify({ node_tokens: !ticketReadonly && process.argv.includes("--governance-experience") ? {alice:tokens.node_alice,bob:tokens.node_bob} : undefined, observe_tokens: !ticketReadonly ? {alice:tokens.feedback_admin} : undefined, feedback_tokens: !ticketReadonly ? {alice:tokens.feedback_admin} : undefined, owner_tokens: !ticketReadonly ? {alice:tokens.owner_alice,bob:tokens.owner_bob} : undefined, experience_profile: experienceProfile, experience_links: await readExperienceLinks(process.env.S12_EXPERIENCE_LINKS_FILE), tokens: { alice: tokens.alice, bob: tokens.bob }, im_source: ticketReadonly ? undefined : tokens.im_source, dataset_tokens: ticketReadonly ? undefined : { dataset_admin: tokens.dataset_admin, dataset_unassigned: tokens.dataset_unassigned }, alert_tokens: { alice: tokens.alert_alice, bob: tokens.alert_bob }, policy_tokens: { policy_maintainer: tokens.policy_maintainer, policy_reviewer_a: tokens.policy_reviewer_a, policy_reviewer_b: tokens.policy_reviewer_b }, view_tokens: { view_maintainer: tokens.view_maintainer, view_reviewer_a: tokens.view_reviewer_a, view_reviewer_b: tokens.view_reviewer_b }, expires_at: new Date(expiresAt).toISOString(), verified, portal: info.portal, b3_read: b3Read, f6: f6Readonly, scenarios: ticketReadonly ? ["ticket", "sales", ...(analyticsReadonly ? ["orders"] : [])] : [] }));
      });
    },
  }], define: { "import.meta.env.VITE_ISOLATED_DEMO": JSON.stringify("1"), "import.meta.env.VITE_LANGFUSE_HOST": JSON.stringify("http://127.0.0.1:1"), "import.meta.env.VITE_LANGFUSE_PROJECT_ID": JSON.stringify("") },
  server: { host: "127.0.0.1", port: 0, proxy: { "/v1/isolated-mcp": {target:info.runtime,changeOrigin:false}, "/v1": info.runtime,
    "/console": { target: info.console, rewrite: path => path.replace(/^\/console/, "") } } } });
  checkInterrupted();
  await new Promise((ready, reject) => { server.httpServer.once("error", reject); server.httpServer.listen(0, "127.0.0.1", ready); });
  checkInterrupted();
  base = `http://127.0.0.1:${server.httpServer.address().port}`;
  portal = await createServer({ configFile: false, envDir: temporary, cacheDir: join(temporary, "portal-vite-cache"), root: join(root, "apps/portal-web"), plugins: [vue(), {
    name: "isolated-portal-identity",
    configureServer(vite) {
      vite.middlewares.use(async (request, response, next) => {
        if (f10Readonly && Date.now() >= expiresAt) { response.statusCode = 410; response.end("DEMO_EXPIRED"); return; }
        if (request.url?.split("?")[0] !== "/__demo/info") return next();
        const origin = `http://127.0.0.1:${portal.httpServer.address().port}`;
        if (request.method !== "GET" || request.headers.host !== new URL(origin).host || (request.headers.origin && request.headers.origin !== origin)) { response.statusCode = 403; response.end(); return; }
        response.setHeader("Cache-Control", "no-store"); response.setHeader("Referrer-Policy", "no-referrer"); response.setHeader("Content-Type", "application/json");
        response.end(JSON.stringify({ experience_profile: experienceProfile, experience_links: await readExperienceLinks(process.env.S12_EXPERIENCE_LINKS_FILE), scenarios: ticketReadonly ? ["ticket", "sales", ...(analyticsReadonly ? ["orders"] : [])] : [], tokens: { alice: tokens.alice, bob: tokens.bob }, console: base + "/demo", expires_at: new Date(expiresAt).toISOString(), ...(f10Readonly ? {profile: "f10-readonly-v1", tools: f10Tools} : {}) }));
      });
    },
  }], define: { "import.meta.env.VITE_ISOLATED_DEMO": JSON.stringify("1") },
  server: { host: "127.0.0.1", port: 0, proxy: { "/v1/isolated-mcp": {target:info.runtime,changeOrigin:false}, "/v1": info.runtime, "/console": { target: info.console, rewrite: path => path.replace(/^\/console/, "") } } } });
  checkInterrupted();
  await new Promise((ready, reject) => { portal.httpServer.once("error", reject); portal.httpServer.listen(0, "127.0.0.1", ready); });
  const portalUrl = `http://127.0.0.1:${portal.httpServer.address().port}/demo.html`;
  info.portal = portalUrl;
  checkInterrupted();
  console.log("DEMO_PHASE: browser-validation");
  tests = spawn(process.execPath, ["--test", "--test-concurrency=1", "--test-timeout=30000", ...(f10Readonly ? ["scripts/tests/f10-manual-browser.test.mjs"] : f6Readonly ? ["apps/console-web/tests/browser/order-metrics-demo.test.mjs", "apps/console-web/tests/browser/sales-readonly-demo.test.mjs", "apps/console-web/tests/browser/ticket-readonly-demo.test.mjs"] : ticketReadonly ? [analyticsReadonly ? "apps/console-web/tests/browser/order-metrics-demo.test.mjs" : salesReadonly ? "apps/console-web/tests/browser/sales-readonly-demo.test.mjs" : "apps/console-web/tests/browser/ticket-readonly-demo.test.mjs"] : ["apps/console-web/tests/browser/dingtalk-inbox.test.mjs", "apps/console-web/tests/browser/demo-alerts.test.mjs", "apps/console-web/tests/browser/a-demo-navigation.test.mjs", "apps/console-web/tests/browser/e2e.test.mjs", "apps/console-web/tests/browser/local-demo-trace.test.mjs"])],
    { cwd: root, env: { ...safeEnv, S12_BROWSER_URL: base, S12_RUNTIME_URL: info.runtime, S12_TEST_TOKEN_FILE: info.tokens,
      S12_BROWSER_EVIDENCE: evidence, S12_PORTAL_URL: portalUrl, B3_READ_DEMO: b3Read ? "1" : "", F6_READONLY: f6Readonly ? "1" : "", PLAYWRIGHT_MODULE: config.playwright }, stdio: "inherit" });
  const [code] = await once(tests, "exit"); if (code !== 0) throw new Error("Demo main-chain browser validation failed");
  checkInterrupted();
  verified = JSON.parse(await readFile(join(evidence, "result.json"), "utf8"));
  if (f6Readonly) {
    verified = { scenarios: await Promise.all(["ticket", "sales", "orders"].map(async name => JSON.parse(await readFile(join(evidence, `${name}-result.json`), "utf8")))) };
    await writeFile(join(evidence, "f6-result.json"), JSON.stringify(verified, null, 2));
  }
  if (b3Read) {
    const contexts = fixtureLog.split("\n").filter(line => line.startsWith("B3_VERIFIED ")).map(line => JSON.parse(line.slice(12)));
    for (const runId of [verified.run_id, verified.failed_run_id]) {
      if (contexts.filter(row => row.run_id === runId && row.call_id === "ticket-read" && row.verified).length !== 1)
        throw new Error("B3 browser run lacks exactly one verified Gateway/MCP context");
    }
    await writeFile(join(evidence, "b3-contexts.json"), JSON.stringify(contexts, null, 2));
  }
  await writeFile(join(temporary, "access.json"), JSON.stringify({ url: base + "/demo", expires_at: new Date(expiresAt).toISOString(), pid: process.pid }), { mode: 0o600 });
  console.log(`DEMO_READY ${base}/demo expires=${new Date(expiresAt).toISOString()} pid=${process.pid} portal=${portalUrl}`);
  while (!verifyOnly && !interrupted && Date.now() < expiresAt && fixture.exitCode === null) await sleep(500);
} catch (error) { console.error(error.message); process.exitCode = 1; }
finally {
  clearTimeout(expiryTimer);
  const cleanup = await cleanupDemo({ tests, portal, server, fixture,
    writeEvidence: async () => {
      await mkdir(evidence, { recursive: true });
      await writeFile(join(evidence, "fixture.log"), fixtureLog);
    },
    removeTemporary: () => rm(temporary, { recursive: true, force: false }),
  });
  for (const error of cleanup.errors) {
    console.error("DEMO_CLEANUP_FAILED:", error.message, error.cause?.message || "");
    process.exitCode = 1;
  }
  if (info && cleanup.removed) {
    try { await access(info.tokens); console.error("Demo test token file remains"); process.exitCode = 1; }
    catch { console.log("CLEANUP: demo stopped; ephemeral test token file removed; original databases untouched"); }
  }
  if (cleanup.removed) console.log("CLEANUP: owned demo temporary root removed");
  else console.error("DEMO_CLEANUP_UNCONFIRMED: owned temporary root retained:", temporary);
  process.off("SIGINT", stop); process.off("SIGTERM", stop);
}
