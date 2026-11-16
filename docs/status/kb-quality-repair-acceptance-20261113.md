# KB 质量修复 8 项 统一验收（2026-11-13）

执行：primary B（父）＋ 三路（B1 后端 / B2 前端 / B3 独立判据与审计）。基线 HEAD `c23fedc`（保留其 8 条未提交文档改动）。
判据：`docs/status/kb-quality-repair-p1-criteria-b3-20261113.json`（P1 五项，22 before-FAIL + 18 正例 + 39 反例，FROZEN）
终局：`kb-quality-repair-p1-review-b3-20261113.{json,md}`、`kb-quality-repair-p2-review-b3-20261113.{json,md}`

## 1. 八项判定（B3 独立终局）

| 项 | 判定 | 关键修复 | 独立核验要点 |
|---|---|---|---|
| QR01 KB 风险门禁不同源 | **PASS** | 风险/预算只认**待保存 agent 版本快照**；无快照 `422 KB_AGENT_SNAPSHOT_REQUIRED`；伪造/空壳不退化；legacy `/v1/rag/validate` KB 分派同源；`/match` 兜底改中性 `KB_REJECTED` | 自己跑 40 passed；`retrieval_limit_of(agent)` 已无 config 形参 |
| QR02 身份切换/迟到响应 | **PASS** | 单计数器代次（身份+目标）+ `kbFenced`（迟到**成功与错误**都丢弃）+ abort + 同 tick 清六组状态 + `:key` 重建 + 在途写转"未知"不重发 | 1228 passed；写 unknown 进台账不重发 |
| QR03 子集/追加致旧版失效 | **PASS** | `version_members` 按冻结成员校验；完整性三码（`KB_MEMBER_MISSING`/`KB_CONTENT_DRIFT`/`KB_INTEGRITY_MISMATCH`）；`execution.py` 收敛为同一实现 | `verify_version` 未被削弱；`/match` 不再伪装未授权 |
| QR04 物理删除破坏旧版 | **PASS** | `409 KB_DOCUMENT_REFERENCED` + 引用版本清单（含 retired）+ action 引导；拒绝零行删除 + 1 条 denied 审计；删除推进 revision；reindex 写行前短事务复核 | 引用检查在 `session.delete` **之前**；撤权后历史仍 404/403 |
| QR05 预览前 8 块误当完整集 | **PASS** | 服务端 `document_count` 完整集 + `bindPreview` 上下文签名；缺失判"不可判定" | `wizardBuildGuard`/`wizardBlocked` 未删 |
| QR06 非法摘要致 busy 永锁 | **PASS** | 校验前置（不派发）+ `finally` 复位；未知（无响应）持锁 + 只读收口不重发；同根检查覆盖 6 个动作；R-8 文件内栅栏补齐 | 唯一 busy 置位在 try 前、唯一复位在 finally |
| QR07 演示步骤证据范围写大 | **PASS** | HB04 的 409 标为 **API 探针**（`expected_revision=99`）、双标签页 UI 标未实测；C04 的 409/403 纠正为 **`/tool-compatibility` 只读 GET**、保存被拒标未实测 | 与 `smoke-record.json.api_cas_probe` 逐字一致；C04 receipts 路径含 `/tool-compatibility`、writes 6 条不含 |
| QR08 runbook 版本与增量不一致 | **PASS** | 删"全程零生产代码改动"；区分历史 HB 零改动与后续真实增量；candidate16 覆盖到 **R-KB 批**（父修正一处低报）；新增 §0.1 Skill 链证据分档 | manifest 2286 项含 `rag/kb.py`/`0024_rag_kb_v1.py` |

**8 PASS / 0 PARTIAL / 0 FAIL**。B3 明确：8 项达成限于"本地合成 + 有界"，`requires_actual_product_flow` 与 `requires_new_frozen_candidate` 另计（见 §3/§4）。

## 2. 统一验收证据

### 2.1 真实后端 API 链（`scripts/verify_kb_quality_repair_e2e.py`，fixture 真实 runtime + **签名 JWT 身份** + 持久化）
证据：`docs/evidence/kb-quality-repair-20261113/api/{live.json,api/*.json}`（18 个逐请求 JSON）

| 步骤 | 结果 |
|---|---|
| 建 KB（char-fixed 256）+ 上传 2 文档（big 9 块 / small） | 201 |
| **QR05** 预览 `limit=2` → `total_chunks=8`、`document_count=2`、样本 2 块 | **PASS**（完整集来自服务端，非样本推断） |
| **QR01** 无快照 422 / confidential 409 / 额外工具 409 / public+echo 200 | **PASS** |
| **QR03** 仅选 A 建 v2 → validate 200；追加 C 后同引用仍 200、digest 不变 | **PASS** |
| **QR04** 删除被引用成员 → 409 `KB_DOCUMENT_REFERENCED` + `referenced_versions=[{1,retired},{2,active}]` + action；结构化 JSON 体 | **PASS** |
| 旧版本详情/召回在拒绝后仍可用 | 200 / matched |

### 2.2 真实页面证据（`docs/evidence/kb-quality-repair-20261113/page/kb-list-alice.png`）
- `/manage/knowledge` 页面正常渲染（KB 工厂 / 旧单文档兼容双 Tab）
- 页面输入**真实 alice 令牌** → "知识库身份已核验"
- 点"读取KB列表" → 表格出现本批对象 `kbq-e2e-40c09d`：**文档数 3 / 当前索引版本 v2 / 挂载 0 / 启用 / owner human:alice**（服务端权威聚合）

**页面级限制（如实）**：浏览器工具（IAB）**不支持文件选择器**，故"页面内多文档上传→预览→建索引"的 DOM 全链**未做**；该段由 §2.1 的真实后端链覆盖。**不宣称 PASS_PRODUCT**。

### 2.3 组合回归
| 范围 | 结果 |
|---|---|
| runtime KB 定向四套 | **40 passed** |
| console-api 全量 | **2885 passed**（仅剩既有 h8 bookmarks 1 项） |
| console-web 全量 + build | **1237 passed** + `vue-tsc`/`vite build` 通过 |
| 迁移 + ORM 一致性 | `test_migrations`+`test_s7_state` **24 passed**；`compare_metadata` **diff=0**，head **0025** |
| legacy RAG / selected / F3 / F4 | 见 2.4（未逐套重跑全量；定向与 8 项受影响路径已覆盖） |

### 2.4 既有失败（分层披露，不 skip、不降阈值）
- **公共语义矩阵 9 项 + v8 import revision 6 项**（NL→工具规划产品缺口，共 15）：本批未触碰该路径，状态不变
- **neural/生成约 5 项**：本机模型环境 503
- **console h8 bookmarks 1 项**：前批 WIP
- 本批**新增回归 0**（历史上 contract_openapi 16 项已在前一批修复并记录）

## 3. 本轮新发现并修复的缺陷（超出 8 项清单）

| ID | 来源 | 内容 | 处置 |
|---|---|---|---|
| I-Q-01 | 父·真实后端验收 | QR04 的 409 用 `HTTPException(detail=dict)` → 全局 handler 把 detail `str()` 成 **Python repr** 且顶层 `code=CONFLICT`，前端无法解析、稳定码丢失 | 改 `JSONResponse` 保留结构化 `{code,message,kb_id,kb_doc_id,filename,referenced_versions,action}` + `X-KB-Code`；测试断言同步改严 |
| I-01 | B3 P1 独审 | 父在 Console 保存路径传了版本绑定，但 `draft_service` 先校验后写行 → **首次"新建版本+KB 挂载"会 422** | 保存只传待保存 config 载荷（不声明绑定）；发布路径保留绑定；新增 `test_rag_kb_gate_snapshot.py` 3 项 |
| R-10 | B2 反馈 | `QR02-B-workbench` 静态表达式恒真、不可证伪 | 改结构口径（token watcher + clearAll 覆盖面 + kbFenced + dispose），B3 sidecar 记录 |

父侧另修：误伤 legacy `_validate_config`（同名 json 片段）已还原，legacy 单文档路径保持 `{config}`。

## 4. 固定候选（按评审结论剥离）

评审结论（用户已批准"按结论执行"）：**候选创建从 8 项验收中剥离**，因当前仍有 15 项产品缺口 + 5 项环境失败未决，此时冻结会把未确认状态固化为"最新权威包"。
故本轮**未创建新固定候选**；`candidate16`（`6dca5abb…`，2286 文件）覆盖到 R-KB 批，**不含 F3/F4/§57/本轮修复**。候选创建待 8 项 + 后续主线出口后独立执行。

## 5. 未覆盖/残差（如实）

E4 页面级 DOM（QR02/04/05/06 的 390/键盘）、跨标签页"预览→建索引"间增删文档（R-3）、QR04 复核→提交极短窗口、QR04 删除端点**无页面入口**（仅 API 级可验）、408/429 未并入 unknown、QR06 未知回归仅组件本地态（I-P2-02，交叉身份台账需 manager 侧）、定时轮询/重索引进度 UI、F3-SKL-03 真实评测回放与 Builder 勾选（本轮外）、新固定候选。

## 6. 边界

仅本地合成；真实 HTTP 仅回环；不接真实业务/付费模型/生产/正式通知；**未提交推送**；历史 FAIL 与旧候选/证据未改判、未覆写。

## 全量回归（最终）

| 分类 | 数量 | 性质 |
|---|---|---|
| 语义矩阵 independent_c | 9 | 产品缺口（NL→工具规划），本批未触碰 |
| 语义矩阵 v8 import revision | 6 | 同族产品缺口 |
| r2_rag_neural_quality / security | 4 | 本机 neural 环境 503 |
| r2_rag_generation_quality | 1 | 本机生成模型环境 |

**合计 20 failed / 4769 passed / 7 skipped**，与批次开始前基线一致 ⇒ **本批新增回归 0**。
