/**
 * F4-1 前端：A/B 召回对比 adapter（parseKbRecallCompare / recallKbCompare）。
 * 锚点：
 * - 两侧结果各自经 parseKbRecall 严格回验（模式/参数/排名/阈值/匹配标记）
 * - 差异计数必须与两侧 results 条数一致，否则判形状无效（不采用）
 * - 两侧 kb_id / query_sha256 必须与请求一致（拒绝串身份/串query）
 * - 差异条目必带 chunk_id/filename/ordinal；overlap 带双侧 rank/score 与位次差
 */
import assert from "node:assert/strict";
import test from "node:test";
import {moduleUrl} from "./support/compile-query-modules.mjs";

const kb = await import(moduleUrl(new URL("../src/rag-kb.ts", import.meta.url)));

const KB_ID = "6f1c2b8a-1f1e-4c47-9b4b-1234567890ab";
const DIGEST = "a".repeat(64);
const QUERY_SHA = "b".repeat(64);
const CHUNK1 = "c".repeat(64);
const CHUNK2 = "d".repeat(64);

const DOC_ID = "11111111-1111-4111-8111-111111111111";
const TEXT = "合成事实A：GW200 保修期三年。";
/** 召回命中行（严格满足 parseKbRecallHit：chunk_id=docId:ordinal、文本长度=end-start、span 带 term 且逐字一致）。 */
const hit = (rank, chunkSha, score, ordinal) => ({
  chunk_id: DOC_ID + ":" + ordinal,
  rank,
  score,
  ordinal,
  filename: "policy.txt",
  text: TEXT,
  start: 0,
  end: Array.from(TEXT).length,
  kb_doc_id: DOC_ID,
  chunk_sha256: chunkSha,
  spans: [{start: 0, end: 5, term: TEXT.slice(0, 5)}],
  stage_scores: {keyword: score},
});

const payload = (mode, k, results, version = 1, digest = DIGEST) => ({
  schema: "local-synthetic-kb-search-v1",
  kb_id: KB_ID,
  version,
  index_digest: digest,
  query_sha256: QUERY_SHA,
  mode,
  params: {k, threshold: 0, rrf_k: 60},
  matched: results.length > 0,
  results,
  stages: {keyword: [], bm25: [], vector: [], fusion: [], rerank: []},
  algorithm: {keyword: "synthetic-keyword-v1"},
});

const response = (left, right, counts, extra = {}) => ({
  schema: "local-synthetic-kb-recall-compare-v1",
  kb_id: KB_ID,
  query_sha256: QUERY_SHA,
  left,
  right,
  diff: {
    overlap: [{
      chunk_id: CHUNK1, filename: "policy.txt", ordinal: 0,
      left_rank: 1, right_rank: 2, left_score: 3.0, right_score: 1.5, rank_delta: -1,
    }],
    only_left: [{chunk_id: CHUNK2, filename: "policy.txt", ordinal: 1, rank: 2, score: 1.0}],
    only_right: [],
    counts,
  },
  same_version: true,
  same_params: false,
  note: "同版本",
  ...extra,
});

const LEFT = {mode: "keyword", k: 3, threshold: 0, rrf_k: 60};
const RIGHT = {mode: "hybrid", k: 2, threshold: 0, rrf_k: 60};

test("合法响应：两侧解析 + 差异计数一致 + 位次差保留", () => {
  const left = payload("keyword", 3, [hit(1, CHUNK1, 3.0, 0), hit(2, CHUNK2, 1.0, 1)]);
  const right = payload("hybrid", 2, [hit(1, CHUNK1, 2.0, 0), hit(2, CHUNK1, 1.5, 0)]);
  const parsed = kb.parseKbRecallCompare(response(left, right, {left: 2, right: 2, overlap: 1, only_left: 1, only_right: 0}), {left: LEFT, right: RIGHT});
  assert.equal(parsed.left.results.length, 2);
  assert.equal(parsed.diff.counts.overlap, 1);
  assert.equal(parsed.diff.overlap[0].rank_delta, -1);
  assert.equal(parsed.diff.only_left[0].chunk_id, CHUNK2);
  assert.equal(parsed.same_version, true);
  assert.equal(parsed.same_params, false);
});

test("差异计数与两侧结果不一致 → 判形状无效（不采用）", () => {
  const left = payload("keyword", 3, [hit(1, CHUNK1, 3.0, 0)]);
  const right = payload("hybrid", 2, [hit(1, CHUNK1, 2.0, 0)]);
  assert.throws(() => kb.parseKbRecallCompare(
    response(left, right, {left: 5, right: 1, overlap: 1, only_left: 0, only_right: 0}), {left: LEFT, right: RIGHT}));
});

test("两侧 kb_id / query_sha256 与请求不一致 → 拒绝", () => {
  const left = payload("keyword", 3, [hit(1, CHUNK1, 3.0, 0)]);
  const right = {...payload("hybrid", 2, [hit(1, CHUNK1, 2.0, 0)]), query_sha256: "e".repeat(64)};
  assert.throws(() => kb.parseKbRecallCompare(
    response(left, right, {left: 1, right: 1, overlap: 1, only_left: 0, only_right: 0}), {left: LEFT, right: RIGHT}));
});

test("一侧模式/参数与请求不一致 → 拒绝（parseKbRecall 回验）", () => {
  const left = payload("keyword", 3, [hit(1, CHUNK1, 3.0, 0)]);
  const right = payload("keyword", 2, [hit(1, CHUNK1, 2.0, 0)]); // 请求的是 hybrid
  assert.throws(() => kb.parseKbRecallCompare(
    response(left, right, {left: 1, right: 1, overlap: 1, only_left: 0, only_right: 0}), {left: LEFT, right: RIGHT}));
});

test("schema 不符 / 差异条目缺 chunk_id → 拒绝", () => {
  const left = payload("keyword", 3, [hit(1, CHUNK1, 3.0, 0)]);
  const right = payload("hybrid", 2, [hit(1, CHUNK1, 2.0, 0)]);
  const bad = response(left, right, {left: 1, right: 1, overlap: 1, only_left: 0, only_right: 0}, {schema: "other"});
  assert.throws(() => kb.parseKbRecallCompare(bad, {left: LEFT, right: RIGHT}));
  const broken = response(left, right, {left: 1, right: 1, overlap: 1, only_left: 0, only_right: 0});
  broken.diff.only_left = [{filename: "policy.txt", ordinal: 1, rank: 2, score: 1.0}];
  assert.throws(() => kb.parseKbRecallCompare(broken, {left: LEFT, right: RIGHT}));
});

test("recallKbCompare：请求体按两侧参数组装（含可选 version）", async () => {
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    calls.push({url: String(url), body: JSON.parse(init.body)});
    const left = payload("keyword", 3, [hit(1, CHUNK1, 3.0, 0)], 2);
    const right = payload("hybrid", 2, [hit(1, CHUNK1, 2.0, 0)], 1, "f".repeat(64));
    return new Response(JSON.stringify(response(left, right,
      {left: 1, right: 1, overlap: 1, only_left: 0, only_right: 0}, {same_version: false})),
      {status: 200, headers: {"content-type": "application/json"}});
  };
  const read = await kb.recallKbCompare(KB_ID, "  GW200  ", {...LEFT, version: 2}, {...RIGHT, version: 1}, {token: "t"});
  assert.equal(read.kind, "ok");
  const [call] = calls;
  assert.match(call.url, /\/kbs\/[0-9a-f-]+\/recall-compare$/);
  assert.deepEqual(call.body, {
    query: "GW200",
    left: {mode: "keyword", k: 3, threshold: 0, rrf_k: 60, version: 2},
    right: {mode: "hybrid", k: 2, threshold: 0, rrf_k: 60, version: 1},
  });
  assert.equal(read.value.same_version, false);
});

test("recallKbCompare：空 query 直接拒绝（不发请求）", async () => {
  let called = false;
  globalThis.fetch = async () => { called = true; return new Response("{}", {status: 200}); };
  await assert.rejects(async () => kb.recallKbCompare(KB_ID, "   ", LEFT, RIGHT, {token: "t"}));
  assert.equal(called, false);
});
