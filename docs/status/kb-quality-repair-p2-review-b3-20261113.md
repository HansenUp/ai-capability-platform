# P2 独审 + 8 项终局判定 — B3（非作者）

日期：2026-11-13 19:45（Asia/Shanghai）。机器可读版：`docs/status/kb-quality-repair-p2-review-b3-20261113.json`。
判据：P1 v1 **未改写**；sidecar 1（QR01-P3 收窄）、**sidecar 2（R-10：QR02-B-workbench 改结构口径，新增）**。
B3 未改生产代码/判据/他人证据；未提交推送；仅本地合成。

**结论：QR06 PASS、QR07 PASS、QR08 PASS（附 1 条低报表述需改一词）→ QR01–QR08 八项全部达成（8 PASS / 0 PARTIAL / 0 FAIL）；满足进入统一验收的前提，但账本 `final_gate` 的两项硬条件（真实页面全链、新固定候选）仍未完成。**

---

## 0. 独立核验（B3 亲自执行，不采信自述）

| 项 | 命令 | 结果 | 与作者自述 |
|---|---|---|---|
| 前端全量 | `cd apps/console-web && node --test tests/*.test.mjs` | **1237 passed / 0 fail**（11.7s） | 一致 |
| runtime 定向四套 | `.venv/bin/python -m pytest test_kb_quality_repair_p1.py test_rag_kb_v1.py test_rag_kb_reindex.py test_rag_kb_recall_compare.py -q` | **40 passed**（11.1s） | 一致 |

未由 B3 重跑：`npm run build`、console-api 全量 2882。

---

## 1. QR06 判定：**PASS**（含 R-8 文件内栅栏收敛）

| 核对点 | 结论 | 我核到的证据 |
|---|---|---|
| 不合法输入**不派发** | PASS | `rag-kb.ts::submitKbRegression` 首行 `validateKbRegressionSubmit(...)`，返回 reason 时 `ports.error` + `{kind:'blocked'}` → 未 `busy`、未生成 request_id、未调 adapter；校验项：evalset uuid/`state==='frozen'`/agent_version 1–32/摘要非空·无空白·64 位小写 hex/`consent===true`。测试 11 例断言"派发计数 0 且 busy 从未置位" |
| **7 类失败 busy 全部复位** | PASS | 唯一 `ports.busy` 在 try 之前，唯一复位在 `finally{ports.idle()}`；覆盖 ①非法输入（不经 busy）②同步 throw（`localError` 分支）③4xx→rejected ④5xx→unknown ⑤无 status（网络/超时/中止）→unknown ⑥2xx 形状无效→unknown ⑦stale→stale。测试逐类断言"置位 1 次/复位 1 次"平衡 |
| **未知结果不被当"未发生"** | PASS（有界） | 无 status / 5xx / 2xx 形状无效 → `ports.unknown({evalset_id,request_id})` 持锁；入口 `if(regressionBusy||pendingRegression)return`；按钮禁用 + 顶部 aria 区显示**原 request_id** 与"未自动重发，也未当作未发生"；`acknowledgeRegression` 只清锁不提交；测试断言 fetch 调用数仍为 1。有界性见 I-P2-02 |
| `finally` 只复位 transient busy | PASS | `finally` 仅 `ports.idle()`；`unknown` 登记在 finally 之前完成，两者不互相吞噬 |
| R-8 文件内栅栏 | PASS | `watch(props.token,{flush:'sync'})`+`clearAll`；`watch(props.kb.kb_id)`；`onBeforeUnmount→fence.dispose()`；全部 adapter 调用走 `kbFenced` 的 `context`（不再直传 `props.token`）；文件 SHA `13f540b3…→b62cb6c4…` |
| 同根动作不再锁 busy | PASS | `loadEvalsets/createEvalset/saveCasesTo/freezeEvalset/runRecall/runCompare` 均 `try…finally`，stale 先返回不赋值 |
| 未削弱既有行为 | PASS | 仍走既有 `startKbEvalRegression`（同一 `quality_regressions.Start`）；既有 ui-wiring 文案断言未改；新增 9 例、既有断言零删改 |

> R-10 已确认 B2 指出的判据缺陷成立：v1 的 `QR02-B-workbench` 静态表达式恒真、不可证伪。B3 已出 **sidecar 2** 改为结构口径（token watcher + clearAll 覆盖面 + kbFenced + dispose），并逐条核到四项均满足 → 该条按修订口径 **PASS**（不再依赖"父级卸载"的替代论证）。

---

## 2. QR07 判定：**PASS**

| 核对点 | 结论 | 证据（逐字对账） |
|---|---|---|
| HB04 标为 **API 探针 expected_revision=99** | PASS | runbook §10 条目1："已验的是 **API 探针**——对 `POST {console}/agents` 以陈旧 `expected_revision=99` 提交 → 409 `draft revision conflict; read the current draft before saving again`"。对照 `hb04-smoke/smoke-record.json` → `api_cas_probe.steps[1]` = `{"action":"upsert with expected_revision=99 (stale)","status":409,"detail":"draft revision conflict; read the current draft before saving again"}` —— **逐字一致** |
| HB04 标"双标签页 UI 未实测" | PASS | runbook 次段："**未实测**：两个标签页同时打开同一草稿、A 保存后 B 再保存的 UI 流程…不得引用 HB04 冒充 UI 已测"。证据侧 `ui_walkthrough` 仅 agents list / builder form / step1 校验 / step2 / step4 保存，**无双标签页步骤** → 与"未实测"一致（既没虚报，也没漏报已完成项） |
| C04 标为 **只读 GET `/tool-compatibility`** | PASS | runbook §10 条目2；`section48-ui-c04-owner-01/case/live.json` 四条 409/403 回执 `path_and_query` **全部**含 `/tool-compatibility?expected_catalog_digest=…`：`form-stale-schema409`(409)、`assistant-stale-schema409`(409)、`form-revoked-binding403`(403)、`assistant-revoked-binding403`(403) |
| "只读"定性有路由依据 | PASS | console-api `builder_tool_compatibility_api_v1.py:12 @router.get("/agents/{agent_id}/versions/{version}/tool-compatibility")`、`builder_tool_compatibility_v1.py:183 @router.get("/{session_id}/tool-compatibility")` —— 该路径**仅 GET、无 POST**，故 409/403 必然是只读查询 |
| "该场景 6 个 write 不含这两次" | PASS | `writes` 恰 6 条：`form-none-r1`、`create-session`、`assistant-inherit-proposal`、`human-inherit-confirm-r2`、`form-selected-r3`、`human-explicit-none-r4`（POST /console/agents 或 /console/builder/…），**无一条**指向 tool-compatibility |
| C04 标"保存被拒未实测" | PASS | runbook 次段明确"**未实测**：以'保存被拒'形式复现（`POST /console/agents` 因旧指纹/撤权返回 409/403）…须新冻结场景并留当前原始回执" |
| 旧事实未改 / 未测项不称 PASS | PASS | `git diff`：§10 仅改写这 2 条（+6/−2），条目 3/4/5 一字未动；改写后两条均以"已验/未实测"分列，**无 PASS 字样**；没有把新证据回填成"旧 HB04/C04 已发生" |

---

## 3. QR08 判定：**PASS**（附 1 条低报表述 I-P2-01）

| 核对点 | 结论 | 证据 |
|---|---|---|
| 删除"全程零生产代码改动" | PASS | `git diff` 首段整句被替换为"**版本与增量口径（QR08 校准，勿再引用"全程零生产代码改动"）**"；全文该短语仅剩第 3 行的**禁止性引用** |
| 区分历史 HB 零改动 vs 后续真实增量 | PASS | 第 4 行"历史 HB（HBO0–HB07 及 candidate12）…该阶段'零生产代码改动'仅对它自己成立"；第 5 行"C批/R-KB批/F3批/F4批 及本轮 QR01–QR08 **均为真实生产代码增量**" |
| F3/F4/§57/本轮无固定候选 | PASS | 第 6 行明确；B3 复核 candidate16 manifest：**无** `runtime/rag/kb_reindex.py`（F4）、**无** `capability_factory` 模块（F3）→ 声明成立 |
| candidate16 覆盖范围陈述 | **PARTIAL** | runbook 称"只覆盖到 **C批**（archive `6dca5abb…`）"。archive 前缀与 manifest `archive_sha256=6dca5abbccf3f6b6…` 一致；但 manifest 的 2286 个文件**包含 R-KB批产物**：`runtime/rag/kb.py`、`api/rag_kb_v1.py`、`migrations/versions/0024_rag_kb_v1.py`、`tests/test_rag_kb_v1.py`，且 scope 自述"candidate15 **plus** KB first-class object…"。→ **实际覆盖到 R-KB批，不只 C批**（I-P2-01） |
| §0.1 六项成立条件 | PASS | 8 行表逐条命中：评测**零用例执行/硬编码全 pass**（26 行）、挂载**Runtime admin 直写 config.skills、非 Builder 勾选**（27）、**TTL=0 且默认 30s**（28）、**GATEWAY_ENV=dev** 且生产强制 `langfuse:` 前缀（29）、签名**仅间接证明、无 manifest.sig/kid 读回**（30）、**runtime.log 0 字节 / gateway.log 1 行**（32）；另有运行期差异（31） |
| F3-SKL-03 = **PARTIAL** | PASS | 第 37 行"**F3-SKL-03 = PARTIAL**（不是'未做'，也不是 PASS）"并列出 (a) 评测回执零执行、(b) 挂载未经 Builder 勾选，附判定文件 |
| 页面/后端分列与条件披露 | PASS | 第 15 行"均为**页面走查 + 服务端 API 级证据，未做浏览器 PASS_PRODUCT 取证**"；路线 E/F/G 分别标 PASS_WITH_PARTIAL / PASS_API_LEVEL |

---

## 4. 问题清单（4 条）

### I-P2-01（表述，低报）· QR08
runbook 称 `candidate16`"**只覆盖到 C批**"，实际 manifest 含 R-KB批（`rag/kb.py`、`api/rag_kb_v1.py`、`0024_rag_kb_v1.py`），且 scope 自述为 candidate15 **plus** KB first-class object。
→ 方向是**低报**（不会过度宣称），但会让读者误以为路线 F（RAG 工厂 12/12 PASS_API_LEVEL）**没有**固定候选，破坏"每条路径对应候选"的可追溯性，也与同文件"不得把任一旧候选当成当前全部代码"的自我要求不一致。
→ **修法**：改一词"只覆盖到 **R-KB批**（含 C批与 KB 工厂）"，archive 前缀保留。

### I-P2-02（实质，低-中）· QR06
未知回归写的锁 `pendingRegression` 是**组件本地 ref**：无 `localStorage/sessionStorage/indexedDB`、`clearAll()` 在身份/目标变化时清空它、组件**不**上报 `RagKbManager` 的 `unknownWrites`（只 emit `evalsets-changed`）。
→ "未知 ≠ 未发生"仅在**同一身份、同一挂载期**成立；用户切身份或重进页面后，UI 不再提示该未知回归（写可能已执行），实质等同"忘记"，只剩服务端质量回归记录作为唯一痕迹。
→ B2 §7.3 只披露"切身份会清锁"，未披露"其他入口也不会再出现"。**建议**后续把 workbench 未知写上报父级 ledger（机制已存在）或落 sessionStorage。

### I-P2-03（残差）· QR06
`400≤status<500` 一律判"确定拒绝、可重试、不持锁"。**408**（请求超时）语义上服务端可能仍执行；429 一般未执行。当前端点"未通过即未创建"，风险低，但保守性缺一档。建议后续把 408 并入 unknown 族。

### I-P2-04（证据形态）· QR06
B2 的 before 复现脚本（`/tmp/qr06-before/repro.mjs`）与 QR02 静态对比脚本（`/tmp/qr02-frozen/eval.py`）在仓库外一次性运行，后续无法复跑；after 侧有 `tests/rag-kb-workbench-busy.test.mjs`（9 例）可复跑。建议后续把 before 最小化为仓内测试。

---

## 5. 八项终局判定

| 项 | 结论 | 依据 | 未闭合项 |
|---|---|---|---|
| QR01 | **PASS** | 无快照 422 / 风险族 409 / `/match` 同源 / 预算只取快照（R-4/R-5/R-7） | I-01 Console「新建+挂载」首保存待验 |
| QR02 | **PASS** | P1 行为口径通过；P2 起文件内栅栏补齐（`b62cb6c4…`），按 R-10 结构口径通过（sidecar 2） | E4 页面级；Builder `AgentBuilder.vue` KB 区无栅栏（范围外） |
| QR03 | **PASS** | `version_members` 统一口径；三完整性码；`/match` 中性兜底；`execution` 收敛 | `mount-contract` 不做完整性重算（已披露） |
| QR04 | **PASS** | 引用即拒 + 未引用真删 + 撤权仍拒 + 竞态显式失败 | 复核→提交极短窗口；无页面删除入口 |
| QR05 | **PASS** | 完整集只认 `document_count`；`bindPreview` 单点；guard 未放宽 | 跨标签页（R-3）；E4 390/键盘 |
| QR06 | **PASS** | 校验前置不派发；7 类失败 busy 平衡；unknown 持锁不重发；finally 只复位 transient | I-P2-02 / I-P2-03 / 人工只读恢复 |
| QR07 | **PASS** | 两处过度宣称均已按原始证据降级为"API/只读 GET + 未实测" | 无 |
| QR08 | **PASS** | 零改动错误表述已删；历史 vs 增量分列；无候选声明；§0.1 六项齐；SKL-03=PARTIAL | I-P2-01 覆盖范围低报（改一词） |

**统计：8 PASS / 0 PARTIAL / 0 FAIL。**

> **"8 项是否全部达成"**：是，**限于"本地合成 + 有界范围"下的 8 项问题断言**。**不等于**账本 `final_gate` 通过 —— 后者还要求 `requires_actual_product_flow`（真实页面全链）与 `requires_new_frozen_candidate`（覆盖 F3/F4/§57/本轮的新候选），二者均未完成。

---

## 6. 未覆盖 / 残差清单（必须带入统一验收）

| # | 项 | 说明 |
|---|---|---|
| U-01 | **E4 页面级**（QR02/04/05/06） | 390 宽、键盘可达、DOM 级"旧数据不可见"、页面级删除策略、页面级回归 busy/unknown 提示 —— 全未取证。本报告不得被引用为"产品页已验" |
| U-02 | 跨标签页"预览→建索引"间增删文档（**R-3**） | KB revision 不随上传递增，CAS 挡不住 |
| U-03 | QR04 复核→提交极短窗口 | JSON 成员无法建外键；后果是可能留下 `KB_MEMBER_MISSING` 永久不可用版本（非静默错误） |
| U-04 | QR04 删除端点**无页面入口** | web/console-api 零调用 → 删除策略只能 API 级验证 |
| U-05 | **4xx 不含 408/429 区分** | 见 I-P2-03 |
| U-06 | 未知写的只读恢复为**人工路径** | 无服务端按 request 查询回归的端点；叠加 I-P2-02，切身份后线索消失 |
| U-07 | 定时轮询 / 重索引进度 UI | F4 队列只有 API + worker 守卫 |
| U-08 | **F3-SKL-03** 真实评测回放与 Builder 勾选 | 本轮外；保持 PARTIAL，不得升 PASS |
| U-09 | 新固定候选创建 | 按父裁定剥离为独立交付动作；候选16 不含 F3/F4/§57/本轮 |
| U-10 | I-01（P1 遗留） | Console「新建草稿版本 + KB 挂载」首保存可能 422，未由 B3 构造验证 |
| U-11 | 已知基线失败分项 | 15 项语义产品缺口 + ~5 项 neural/生成环境失败，仍需按原日志分项对照（不 skip、不弱断言） |

---

## 7. 是否建议进入统一验收

**建议进入。** 但建议先做 3 件低成本收口（均不阻塞、可在验收同批完成）：

1. **I-P2-01**：runbook 改一词（C批 → **R-KB批**），恢复"路线 F 对应候选"的可追溯性；
2. **I-01**：用真实 Console 保存路径验证"新建版本 + KB 挂载"（若 422，最小修复=首次保存不声明未持久化绑定）；
3. 账本回写 8 项 `status`/证据路径，并把 `p1_gate`/`p2` 状态置为可验收。

统一验收必须覆盖（否则 `final_gate` 不能满足）：真实页面全链（含 U-01）、新固定候选（U-09）、U-11 分项对照、U-08 保持 PARTIAL 不升级。

**明确不宣称**：产品页面已验；候选16 = 当前全部代码（恰相反）；F3-SKL-03 已 PASS；R2/平台整体完成。

---

## 8. 纪律声明

- 未修改生产代码（`services/**`、`apps/**` 零写入）、未改判据 v1、未改他人证据与账本。
- 新增 3 个文件：本报告 `.json`/`.md` + `docs/status/kb-quality-repair-p1-criteria-b3-20261113-addendum2.md`（sidecar 2，记录 R-10 判据修订）。
- 未提交/推送；未联网；未调用付费模型；无凭据输出。
