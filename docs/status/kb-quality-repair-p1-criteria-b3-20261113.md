# KB质量修复 P1（QR01–QR05）冻结判据矩阵 — B3 独立 lane

日期：2026-11-13（Asia/Shanghai）。角色：**B3 独立判据/审计**，非 B1/B2 作者。
机器可读版：`docs/status/kb-quality-repair-p1-criteria-b3-20261113.json`（同内容，逐条 id 对应）。
本文件与 JSON 为 **v1 冻结**：不得为迎合实现而修改；实现与判据冲突时只报冲突与证据。

**本轮 B3 未修改任何生产代码**（`services/**`、`apps/**` 0 处写入），未提交推送，未联网，仅本地合成。

---

## 0. 冻结口径与基线

- 基线 = `git HEAD c23fedc1cc9ac426a2a7a81bc78dc66154274860`，与账本 `baseline.source_sha256` 逐字节一致（B3 用 sha256 复核：`kb.py`、`rag_kb_v1.py`、`rag_mounts.py` 三处 SAME）。
- **冻结期间工作区发生漂移**：B2 在 15:22–15:23 已把 QR05 修复写入 `apps/console-web/src/rag-kb.ts`（`4663aca4…` → `4e4c4419…`）与 `RagKbIngestWizard.vue`（`dc23a332…` → `44aa72f8…`）。因此 before 探针**固定从 `git show HEAD:` 取源**，不受工作区变化影响。见 §7 O1。
- 判据只写“可观测结果”（状态码 / 稳定 code / 字段 / 集合 / DB 行字节 / 组件状态），不接受“看起来不对”。

### 探针与可复现命令

| 探针 | 覆盖 | 命令 |
|---|---|---|
| `docs/evidence/kb-quality-repair-20261113/p1-criteria/probe-backend-baseline.py` | QR01/QR03/QR04 后端机制 + QR02 前端接线事实（16 条） | `.venv/bin/python -I docs/evidence/kb-quality-repair-20261113/p1-criteria/probe-backend-baseline.py` |
| `docs/evidence/kb-quality-repair-20261113/p1-criteria/probe-qr05-baseline.mjs` | QR05 谓词/契约（11 条，源取自 `HEAD:`） | `cd apps/console-web && node ../../docs/evidence/kb-quality-repair-20261113/p1-criteria/probe-qr05-baseline.mjs` |

两份探针各自落 `*.result.json`（本轮已跑，结果见 §2 汇总）。

---

## 1. 父已定政策（原样写入判据，B3 不改）

| 项 | 政策 |
|---|---|
| QR04 | 保守方案 **(a)**：默认**拒绝删除仍被版本引用的成员**（409 + 引用版本 + 可操作说明 + 引导“先建不含该文档的新版本”）；不改存储、**不引入软删除**。 |
| QR02 | 验收口径 = **请求中止 + 身份/目标代次栅栏 + 迟到响应丢弃**；**不要求物理断连**。已派发写未知结果按原 request 保守读回/收口，不静默重发。 |
| QR01 | 以「**待保存 agent 版本快照**」为权威；`/match` 与预检**共用同一快照获取函数**；伪造/缺失快照**不得降级为跳过**风险检查。 |
| QR01+QR03 | 两项改同一函数 `validate_reference` → 合并为一个“口径统一”切片（B1，一次改一次测）。 |
| QR02 证据节奏 | 页面级证据集中到最终统一验收；P1 闸门用组件级反例（受控延迟 HTTP + 身份切换）。 |

---

## 2. before 基线汇总（当前代码已知会 FAIL 的断言清单）

| 组 | 总条数 | before FAIL | 基线已成立（修复后必须仍成立） |
|---|---|---|---|
| 后端 + QR02 接线（probe-backend） | 16 | **13** | 3 |
| QR05（probe-qr05） | 11 | **7** | 4 |
| 合计 | 27 | **20** | 7 |

**before FAIL 清单（逐条 id）**

- QR01：`QR01-B1`（预检不带 agent）、`QR01-B2`（旧 `/v1/rag/validate` 的 KB 分派不带 agent）、`QR01-B3`（`if agent is not None` + `getattr(agent,"config",None) or {}` 使伪造对象退化为空配置放行）、`QR01-B4`（`retrieval_limit(getattr(agent,"config",None) or config)`：无 agent 时预算上限取请求体）
- QR03：`QR03-B1`（`validate_reference` 用全库文档 `verify_version`）、`QR03-B4`（`/match` 把无 `X-KB-Code` 的完整性 409 回落成 `KB_UNAUTHORIZED`）
- QR04：`QR04-B1`（`remove_document` 无版本引用检查）、`QR04-B2`（删除后 `version_detail`/`rollback` 必 409）
- QR02：`QR02-B-list`、`QR02-B-preview`、`QR02-B-recall`（三组件均无 token watcher、无 AbortController）、`QR02-B-fence`（无 generation/epoch，响应无条件赋值）、`QR02-B-workbench`（仅 `watch(props.kb.kb_id)`，recall/cmp/evalsets/receipt 跨身份存活）
- QR05：`QR05-B1`（步骤2被拒）、`QR05-B2`（建索引守卫被拒）、`QR05-B3`（样本集推断）、`QR05-B4`（既有 KB 重索引被误判）、`QR05-B5`（`previewKbChunking` 只发 `{chunking}`）、`QR05-B6`（`parseKbPreview` 丢弃 `document_count`）、`QR05-N5/QR05-B7`（**移除已上传文档后旧预览仍被接受**——守卫漏放）

**基线已成立、修复后必须仍成立（7 条）**：`QR01 不变量`（执行期 `_kb_agent_constraints` 独立门禁）、`QR03-B2`（detail/rollback/recall/执行/召回对比已按版本成员过滤）、`QR03-B3`（`verify_version` 仍逐项比对）、`QR05 未预览/未确认拒绝`、`QR05 切分变化失效`、`QR05 新增上传失效`、`QR05 页首文档 4608 字符=11 块 > limit 8` 的触发条件。

> 说明：计划§3 的三条“已实测”复现（confidential 200 / delete200→detail409 / 子集409）本轮 B3 **未重复搭建 HTTP 夹具**（避免与 B1 争用同一隔离库与 lane），而是以源码机制 + 可执行探针确认同一根因；HTTP 级 before/after 由 B1 定向回归提供，B3 在闸门复核时独立重跑。此差别已在 JSON `known_before_fail_summary.not_executed_by_b3` 记录。

---

## 3. QR01 冻结矩阵（风险门禁不同源）

权威：待保存 agent 版本快照。**成对要求**：正例必须与反例同时通过。

| 类 | id | 要求（可观测） | 证据 |
|---|---|---|---|
| 正 | P1 | public + `tools=[]` 预检 200，`contract.version_fingerprint == 引用 digest` | E2 |
| 正 | P2 | public + `tools=['echo']` 预检 200 | E2 |
| 正 | P3 | **不含** `data_class`/`tools` 键的纯引用 config 仍 200（默认 public/echo 语义保留，不得改成强制新增字段） | E2 |
| 正 | P4 | `/match(agent_id,agent_version)` 与 `/validate(该版本同一 config)` 同一 (KB,config) 结论与 code 一致；clean agent 两侧均放行 | E2 |
| 反 | N1 | `data_class='confidential'` → 409 `KB_RISK_EXCEEDED`，且持久化配置字节不变 | E2 |
| 反 | N2 | 大小写/空白/近义变体（`'Confidential'`/`'PRIVATE'`/`' public '`/`'internal'`）一律拒绝，**不做规范化放行** | E2 |
| 反 | N3 | `data_class` 显式 `null`/`[]`/`{}` → 拒绝，**不回落 public** | E2 |
| 反 | N4 | `tools='echo'`（字符串非列表）→ 拒绝 | E2 |
| 反 | N5 | `tools=['echo','ticket.get']` → 拒绝 | E2 |
| 反 | N6 | 伪造/缺失快照（无 config 可解析的 agent 对象、声明绑定但查不到版本）→ 拒绝，**不得跳过** | E1 |
| 反 | N7 | 拒绝时恰一条 `rag.kb.validate_denied` 审计（`zero_side_effects=true`）+ 被保存对象 config/revision 字节不变 | E2 + E5 |
| 反 | N8 | 调用方自报 `context_metering.limits.retrieval` **不得**抬高有效上限 | E2 |

不变量不得放宽：执行期 `_kb_agent_constraints`（model_free + 无额外工具 + 无辅助上下文 + `data_class==public`）不得被删/放宽；既有拒绝码语义与状态码不变；旧 `synthetic_rag` 门禁不变；拒绝必须 fail-closed（不得 200+警告）。

> **实施提示（来自判据，不是建议放宽）**：既有 `services/runtime/tests/test_rag_kb_v1.py::test_contract_and_validate_and_match_denials` 第 534/553–567 行按**纯引用 config** 断言 200 与各拒绝码。P3 与之一致；若修复把 `/validate` 改成“必须带 agent 绑定”，该既有测试会红——这是**契约变更**，须由父裁定并显式更新测试，不得悄悄改断言。

---

## 4. QR02 冻结矩阵（身份切换与迟到响应）

权威：请求中止 + 身份/目标代次栅栏 + 迟到响应丢弃（**不要求物理断连**）。

| 类 | id | 要求（可观测） |
|---|---|---|
| 反 | B1 | Alice 加载列表后清空/替换令牌 → KB 名称/`kb_id`/owner **不得**仍在 DOM 中 |
| 反 | B2 | 受控延迟下 A 的 `fetchKbList` 在切到 B 后才 resolve → **不得**回填 A 数据 |
| 反 | B3 | A 的迟到 403/500 → **不得**在 B 身份下显示 A 的失败 |
| 反 | B4 | A 的迟到响应**不得触发后续读写**：`createKb` 迟到成功不得在 B 的 token 下 `openDetail`；A 的 detail 迟到成功不得触发 `refreshVersions` |
| 反 | B5 | 切身份后旧召回正文、evalset 列表、`regressionReceipt` **不得**仍可见 |
| 正 | P1 | Bob（本人已授权，含不同 tenant）以自己 token 正常读列表/详情/召回 → 200 且显示 Bob 数据 |
| 正 | P2 | 同一身份重复应用/刷新**不需要**重做前序操作（不得每次渲染都清空） |
| 正 | P3 | 同一身份内切 KB：旧 KB 迟到详情**不得**覆盖新目标 |
| 反 | N1 | 只隐藏/遮蔽 token 字段**不算**修复（断言数据本身不在状态与 DOM） |
| 反 | N2 | 六组状态必须全清：list、detail+selectedKb、versions、wizard、workbench(recall/cmp/evalsets/receipt/pending)、access 表单 |
| 反 | N3 | 只 `abort` 不丢弃**不算**修复：mock fetch 忽略 `AbortSignal` 时仍须被栅栏丢弃 |
| 反 | N4 | 迟到响应不得触发自动重试/补拉（请求计数不得因旧响应增加） |
| 反 | N5 | 已派发写未知结果只按原 request 读回，**不得**在新身份下重放 |
| 反 | N6 | 迟到错误不得同时“复活旧数据” |
| 反 | N7 | 切换后旧数据**同一 tick** 即不可见（不等待新响应覆盖） |

不变量：凭据不落盘/不入日志；后端 404/403 语义不变（前端清理不替代服务端校验）；旧单文档链 `RagKnowledge.vue` 的 generation/abort 语义不被改写。

证据：E3（P1 闸门）；E4 页面证据按父政策推迟到最终统一验收——**不得以组件证据宣称页面已验**。

---

## 5. QR03 / QR04 / QR05 冻结矩阵（要点）

### QR03（子集/追加使旧版本失效）

| 类 | id | 要求 |
|---|---|---|
| 反 | B1 | 仅用 `document_ids=[A]` 建 v1：详情 200 但预检 409 → 必须转 200 |
| 反 | B2 | 全库建 v1 后追加 C，同一冻结引用仍 409 → 必须转 200 |
| 反 | B3 | 挂子集 v1 的 agent 实际 Run 失败（先被全库校验拦）→ 必须能跑，来源只含 A |
| 反 | B4 | `/match` 把完整性失败回落成 `KB_UNAUTHORIZED` → 必须给稳定 `KB_*` 码 |
| 正 | P1–P4 | 子集校验 200/成员只含 A；追加后 digest+成员+chunks 逐字不变；新版本按新集合生效；legacy 链不受影响 |
| 反 | N1–N8 | 成员内容篡改/版本行改写/成员删除 → 409；跨版本 digest 互换 → 拒绝；**不得重算旧 digest 自愈**（DB 字节不变）；`verify_version` 不得变 no-op；退役语义不变；同一口径覆盖 detail/recall/compare/rollback/execution/quality/F4 |

不变量：版本行 write-once（仅 status 可迁移）；digest 绑定 kb_id+chunking+documents+chunks+embedding；无关文档不得影响已固定版本。

### QR04（删除破坏旧版与回滚）—— 政策 (a)

| 类 | id | 要求 |
|---|---|---|
| 反 | B1 | 删除被 v1 引用的 B → 200 `{removed:true}` → 必须 409（稳定码 + 引用版本 + 可操作说明） |
| 反 | B2 | 删除后 detail v1 409 / rollback v1 409 → 拒绝删除后两者必须 200 |
| 正 | P1 | 未被任何版本引用的文档删除正常 200 |
| 正 | P2 | 子集建版后，未进任何版本成员集的文档仍可删（**不得因“有版本存在”一律拒绝**） |
| 正 | P3 | 拒绝删除后该版本 detail 200 / rollback 200 / digest 不变 / 召回字节一致 |
| 反 | N1–N8 | 409+稳定码+版本号+说明；重复删除同码 409；未引用删除必须真删（**不得软删除**）；跨 KB 404；非 owner 404；**保留历史不得绕过权限撤销**（active=false / subjects=[] 后 detail/recall/validate/match 全拒）；F4 竞态不得产生悬空引用且 job 必须显式失败；拒绝不得产生内容副本 |

### QR05（预览样本误当完整文档集）

| 类 | id | 要求 |
|---|---|---|
| 反 | B1/B2 | 两文档（首文档 11 块）+ 真实预览 + 已确认 → 步骤2/建索引守卫必须放行 |
| 反 | B3 | 完整集**不得**由 `items` 样本推断 |
| 反 | B4 | 既有 KB 重索引（历史文档在库、本次只传新文档）可继续 |
| 反 | B5/B6 | 预览与建索引同一文档过滤口径；适配器必须透出服务端 `document_count` |
| 反 | B7 | **移除**一个已上传文档后旧预览必须失效（基线漏放，B3 独有发现） |
| 正 | P1–P4 | 建索引成功且 chunk_count=12/成员=2；预览块与索引块逐字对应；重索引不产生重复业务写；390+键盘可完成 |
| 反 | N1–N8 | 未预览/未确认拒绝（不得自动确认）；切分变化失效；新增失效；**移除失效**；完整集字段缺失判不可判定（不得回落样本）；字段与样本自相矛盾判形状无效；不得用自动重取预览代替失效；**绑定只能在新服务端预览到达时建立**（渲染/参数变化时重算绑定视为放宽） |

不变量：未预览/未确认不得建索引；预览边界与 sha 由服务端计算；预览与建索引同一实现路径；重索引不产生重复业务写。

---

## 6. P1 闸门定义（B3 侧）

### 6.1 单项“通过/不通过”判定

单项 **通过** 需同时满足：

1. 该项 `before_fail` 全部由 FAIL 转 PASS（逐条 id 对照，不接受“整体变好”）；
2. 该项 `positive` 全部成立；
3. 该项 `negative` 全部成立；
4. `invariants_do_not_relax` 经 B3 复核未被放宽（逐条源码/行为核对）；
5. 证据落盘且绑定**修复后 source SHA** 与运行时间。

任一缺项 → 该项 **不通过**。出现下列情况即使正向全绿也判 **needs_changes**：删除 `verify_version` 调用/改 no-op、删除或放宽 wizard guard、用软删除替代拒绝、用隐藏 token 代替清数据、把新字段改成强制项导致既有契约静默失效、为通过而顺带改 P2 范围。

### 6.2 证据类型要求（结构性最强的一条：成对断言必须成对）

| 项 | 最低证据 | 说明 |
|---|---|---|
| QR01 | **E2 + E1** | E2 覆盖正/反成对（含 P4 与 `/match` 一致性）；E1 覆盖伪造快照 |
| QR02 | **E3** | 受控延迟 mock fetch，且必须包含“忽略 abort”的实现；身份切换 |
| QR03 | **E2 + E5 + E1** | E5 证明版本行未被改写（不得重算旧 digest） |
| QR04 | **E2 + E5** | “引用必拒”与“未引用可删”必须成对；E5 证明真删除/无副本 |
| QR05 | **E1 + E2 + E3** | E1 谓词矩阵；E2 真实 preview 与 build 逐字对应；E3 组件链路 |

- **E1** 无模型纯单元（pytest 单元 / node 纯函数）
- **E2** 受控 HTTP（签名合成身份 + 隔离 SQLite，业务动作走真实端点）
- **E3** 组件/适配器级受控延迟 HTTP + 身份/目标切换
- **E4** 真实后端 + 真实产品页面操作（浏览器，390 宽 + 键盘）——**最终统一验收**必需
- **E5** DB 级断言（行存在/缺席、字段字节不变、version 行未被改写）

### 6.3 我（B3）判定“父侧 P1 gate 可开放 P2”的条件

只有在以下全部成立时，B3 才会向父出具 **“P1 gate 可开放 P2”** 结论：

1. **五项全部单项通过**（§6.1 五条对 QR01–QR05 逐项满足）；
2. B3 在**修复后 SHA** 上重跑 §0 的两份探针，**逐条**状态翻转（20 条 FAIL→PASS），且**修复前结果不被覆写**（新旧结果同时保留、以 SHA 区分）；
3. 7 条“基线已成立”的不变量仍成立（无放宽）；
4. 不存在单边修复：每条反例的对应正例同时通过；
5. 每项证据文件命名含 source SHA + 时间，证据与源码 SHA 可对账；
6. 账本 `kb-quality-repair-tasks-20261113.json` 记录每项 before/after SHA、触发步骤、原结果、修复摘要、证据路径、B3 结论。

**B3 不自行开启闸门**：闸门由父主 agent 置 `p2_ready`。B3 只给“可开放/不可开放 + 逐项缺口”。页面级（E4）证据未齐时：P1 闸门**可以**开放（父政策已定 P1 用组件级证据），但结论必须写明“QR02/QR05 页面链未验，留待最终统一验收”，**不得**写成产品页已通过。

**不通过时 B3 输出**：未通过项 id、冲突的具体断言、冲突证据（文件+函数+可观测结果）、以及“是判据问题还是实现问题”的判断。判据问题走 v2 sidecar，实现问题退回作者。

---

## 7. 计划/源码不符点（只报告，不改计划文件）

| id | 位置 | 不符事实 | 影响 |
|---|---|---|---|
| D1 | 计划§3 QR01 修复 vs `parent_decisions.qr01_agent_authority` | 计划未规定 `/validate` 如何取得快照；父决定要求“以待保存 agent 版本快照为权威、`/match` 与预检共用同一快照获取函数”。按计划文本可能做成“读请求体里的 data_class”，仍可与其后保存的版本分离 | 判据以父决定为准，并增补 `QR01-N6/N8` |
| D2 | 计划§3 QR01 验收“match 与直接预检/真实保存结果一致” | console-api 保存路径发的是**待保存 config**（`rag_mounts._validate_kb_config` 透传），`/match` 读**已保存 AgentVersion 行**。草稿≠已保存时本就应不同，“一致”只能限定为“同一快照下一致” | 判据按“同一快照”表述（P4），防止实施为字面一致去改 `/match` 语义 |
| D3 | 计划§3 QR03 根因 | “详情/召回已有按成员过滤”不完整：`rollback`、`recall-compare`、`execution.py::kb_expected` 也已按成员过滤，**只有** `validate_reference` 用全库；“共用路径检查”清单应含 `execution.py`（已正确、不得改坏） | 已由 `QR03-N8` 覆盖 |
| D4 | 计划§3 QR05 修复“如增字段，B 冻结服务端→adapter→组件同一合同” | 服务端 `preview` **早已**返回 `document_count`/`total_chunks`，无需新增字段；缺陷是适配器丢弃 + 组件从样本推断 | 本轮只需 adapter+组件；避免误改服务端契约（B2 已按此落地） |
| D5 | 计划§3 QR01 “已复现…未据此宣称已发生越权” | 需精确化：`execution.py::_kb_agent_constraints` 独立执行四重约束，故执行期确实不会越权；缺陷是**预检与 `/match` 门禁不同源** + 预检可被自报预算/伪造快照绕过 | 判据不声称越权已发生，也**禁止**以“执行期已拦”为由降低预检要求 |
| D6 | 计划§2 表 / §3 编号 / 账本 `priority_order`+`waves` | 三处顺序不一致：§2 表 B2 阶段为 `QR02→QR05`；§3 编号 QR01..QR05；账本 `QR05→QR03→QR01→QR02→QR04` 且 QR05 在 wave1、QR02 在 wave2 | 判据不依赖顺序（五项同等冻结）；建议父统一 |
| D7 | 计划§3 QR03 第二条复现 | 追加文档**不递增** KB revision（append 只插文档行），但会改变 `load_documents` 结果从而改变全库重算输入——机制与计划复现一致，与计划§6 已有澄清不冲突 | 无需新增任务 |

---

## 8. B3 独立发现（超出计划文本）

| id | 严重度 | 发现 | 覆盖 |
|---|---|---|---|
| F1 | **high** | `rag_kb_v1.py::match` 把所有无可 `X-KB-Code` 的完整性拒绝回落成 `KB_UNAUTHORIZED`，把“子集版本/成员缺失/摘要漂移”误报为“未授权”，误导用户改授权并掩盖真实缺陷 | `QR03-B4`、`QR03-N1/N2/N3` 码稳定性 |
| F2 | medium | QR05 基线判定不只过度拒绝，还**漏放**：移除一个已上传文档后旧预览仍被判有效（样本只覆盖剩余文档） | `QR05-B7/N4` |
| F3 | medium | `retrieval_limit(getattr(agent,"config",None) or config)`：无 agent 时预检预算上限取调用方 config，可自报抬高 | `QR01-B4/N8` |
| F4 | medium | 风险块 `getattr(agent,"config",None) or {}` 使任何无 config 的 agent 对象退化为“public + 默认工具”放行 | `QR01-B3/N6` |
| F5 | info | 既有 `test_rag_kb_v1.py` **从未**对子集版本做成功预检（子集只用于 mount-contract 与预算拒绝），故 QR03 缺陷在旧套件中不可见；“套件全绿”不代表修复有效 | QR03 闸门附加要求 |
| F6 | info | QR05 修复形态引入 `previewBinding/bindPreview`。B3 实测：若允许在渲染/参数变化时用当前状态**重算绑定**，“移除上传”会重新变为有效 → 必须显式禁止 | `QR05-N8` |
| F7 | info | P2 预读：`rag-kb.ts::startKbEvalRegression` 同步 throw，`RagKbRecallWorkbench::runRegression` 先置 `regressionBusy` 后调用 → 异常不复位 busy，按钮永久禁用（与计划 QR06 根因一致）。属 P2，本轮不冻结其判据 | P2（未开始） |

---

## 9. 执行顺序偏差（需父记录）

- **O1 判据冻结晚于前端实现**：计划§4.1 要求“冻结判据先于实际写/模型场景”。B3 冻结期间 B2 已落地 QR05（含 9 例测试，当前 9/9 绿）。
  **缓解**：before 探针固定 `git HEAD` 源；判据先独立写出再对照实现；工作区现状只记“预读”，不作闸门结论。
  **影响**：P1 闸门独立性可保持，但**程序要求已被违反**。
- **O2 作者测试先于实现**：B1 已新建 `services/runtime/tests/test_kb_quality_repair_p1.py`（5 例覆盖 QR01/QR03），后端锚点仍为 baseline。
  **缓解**：B3 不采信自述；闸门复核以 B3 探针 + 独立重跑为准；缺口：QR04 尚无作者测试。
- **O3 QR05 预读（非闸门结论）**：以“保留绑定”（组件仅 1 处 `bindPreview`，位于 `runPreview`）重跑，B1–B4、N1–N5 均通过、`document_count` 已在解析结果中；若按当前状态重算绑定则 N5 失败（见 F6）。

---

## 10. 独立性声明

- 与 B1（后端作者）、B2（前端作者）**非作者关系**；结论不采信其自述，全部基于 B3 自开源码与自跑探针。
- **本轮写入文件**（全部为判据/审计/探针，非生产代码）：
  - `docs/status/kb-quality-repair-p1-criteria-b3-20261113.{json,md}`
  - `docs/evidence/kb-quality-repair-20261113/p1-criteria/probe-backend-baseline.{py,result.json}`
  - `docs/evidence/kb-quality-repair-20261113/p1-criteria/probe-qr05-baseline.{mjs,result.json}`
- 首版工作区探针 `probe-qr05-preview-predicate.mjs` 已删除（其结论会被工作区漂移污染，baseline 版取代之；删除记录在此以免被误认为遗失证据）。
- **未触碰**：`services/**`、`apps/**`、`docs/design/**`、账本 `kb-quality-repair-tasks-20261113.json`、任何他人未提交改动。
- 未提交推送；未联网；未调用付费模型；未部署；无凭据输出。
