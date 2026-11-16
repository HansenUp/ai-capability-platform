# P1 独审与闸门判定 — B3（非作者）

日期：2026-11-13 19:05（Asia/Shanghai）。机器可读版：`docs/status/kb-quality-repair-p1-review-b3-20261113.json`（逐条判定 id 与本文一致）。
判据：`kb-quality-repair-p1-criteria-b3-20261113.json` **v1 未改**；QR01-P3 按 `...-addendum1.md`（C1）+ 父裁定 R-4 读作 P3'。
B3 未修改任何被审代码、判据或他人证据；未提交推送；仅本地合成。

**结论：P1 五项全部通过 → P1 闸门可开放 P2（无最小阻塞项）。** 附 1 条需在最终统一验收前解决的跨服务实质风险（I-01）与 4 条待收口事项。

---

## 0. 独立核验运行（B3 亲自执行）

| 项 | 命令 | 结果 |
|---|---|---|
| 后端定向四套 | `.venv/bin/python -m pytest services/runtime/tests/test_kb_quality_repair_p1.py services/runtime/tests/test_rag_kb_v1.py services/runtime/tests/test_rag_kb_reindex.py services/runtime/tests/test_rag_kb_recall_compare.py -q` | **40 passed**（8.10s） |
| 前端全量 | `cd apps/console-web && node --test tests/*.test.mjs` | **1228 passed / 0 fail** |

未由 B3 重跑（如实标注）：console-api 2882 passed、`npm run build`。

---

## 1. 判据逐条判定汇总

| 组 | 条数 | 判定 |
|---|---|---|
| before_fail | 22 | **22 PASS** |
| positive | 18 | **17 PASS + 1 NOT_COVERED**（QR05-P4 属 E4，闸门定义已推迟） |
| negative | 39 | **39 PASS** |
| 合计 | **79** | 0 FAIL、0 PARTIAL |

### 1.1 五项结论

| 项 | 结论 | 闸门 | 关键翻转证据 |
|---|---|---|---|
| **QR01** 风险门禁不同源 | **PASS** | 通过 | 无快照 `200 → 422 KB_AGENT_SNAPSHOT_REQUIRED`；带 confidential 快照 `200 → 409 KB_RISK_EXCEEDED`；`/match` 与预检共用 `kb.agent_snapshot`；预算 `retrieval_limit_of(agent)` 已无 config 形参 |
| **QR02** 身份切换/迟到响应 | **PASS** | 通过（R-8 行为口径） | `watch(token,{flush:'sync'})` → 代次++/abort/在途写转未知/`clearAll()` 六组全清；`kbFenced` 使迟到**成功与错误**均返回 `stale` 且不重试；工作台经 `v-if`+`:key` 卸载重建 |
| **QR03** 子集/追加使旧版失效 | **PASS** | 通过 | `kb.version_members` 按 `row.documents` 顺序解析；`verify_version` 仍逐项比对（未放松）；三码 `KB_MEMBER_MISSING`/`KB_CONTENT_DRIFT`/`KB_INTEGRITY_MISMATCH`；`/match` 兜底改中性 `KB_REJECTED` |
| **QR04** 删除破坏旧版 | **PASS** | 通过（含 1 条有界残差） | 引用 → `409 KB_DOCUMENT_REFERENCED` + `referenced_versions[{version,status}]` + `action`，零删除；未引用 → 真删除 + revision 前进；撤权后历史仍不可读 |
| **QR05** 预览样本当完整集 | **PASS** | 通过（P4/E4 未覆盖） | `previewMismatch` 只认服务端 `document_count`（缺失=不可判定）；`bindPreview` 仅在 `runPreview` 单点建立；guard 未删；`document_count` 已透出 |

### 1.2 逐条判定（压缩表，完整机读见 JSON）

**QR01（4+4+8）**

| id | 判定 | 证据位置 |
|---|---|---|
| B1 | PASS | `kb.py::validate_reference`（agent None → 422 REQUIRED；`data_class != 'public'` → RISK；tools 不在 `([], DEFAULT_TOOLS)` → RISK）；`test_r4_missing_or_hollow_snapshot_is_rejected` |
| B2 | PASS | `rag_validation.py` KB 分派 → `kb.require_agent_snapshot` + `validate_reference(agent=…)` + `kb.denial_audit`；`test_r5_legacy_validate_dispatch_is_same_source` |
| B3 | PASS | 非 dict → `KB_AGENT_SNAPSHOT_INVALID`；`source=='pending' and not config` → REQUIRED；`test_r4` unit/ghost/hollow |
| B4 | PASS | `retrieval_limit_of(agent)` 无 config 形参；`test_r7_budget_source_and_match_consistency` |
| P1–P4 | PASS | `test_r4_p3_*`、`test_r7_*`、`test_rag_kb_v1.py::test_contract_and_validate_and_match_denials` |
| N1–N5 | PASS | `test_r4_p3` 变体循环 `('confidential','Confidential','PRIVATE',' public ','internal')` 全 409；falsy data_class；`tools='echo'`；`['echo','ticket.get']` |
| N6 | PASS | 缺失/半绑定 → 422；声明不解析 → 422 INVALID；失真覆盖已固定版本 → 409 MISMATCH |
| N7 | PASS | `kb.denial_audit` 一行/次、`zero_side_effects=true`；revision/版本数/agent 行不变 |
| N8 | PASS | 请求体 `context_metering` 不再参与（自报 1 仍 200） |

> B1 的翻转形态是 **200→422（缺快照）** 与 **200→409（风险超限）** 两段，而非单一 409。这是 R-4 的直接后果，按裁定判达成。

**QR02（5+3+7）**：B1 `RagKbManager.vue:45`（flush sync + clearAll）；B2/B3 `rag-kb.ts::kbFenced`（stale 覆盖成功与错误）；B4 `create` stale 不 `openDetail`、`refreshDetail` stale 在 `refreshVersions` 之前 return（103 先于 114）；B5 `v-if`+`:key` 卸载（R-8）；P1–P3 与 N1–N7 由 `tests/rag-kb-identity-fence.test.mjs`（10 例，mock fetch **故意忽略 AbortSignal**）覆盖。N1 有一处**有界**：node 侧无真实 DOM，"DOM 中不出现"留 E4。

**QR03（4+4+8）**：B1/B2 由 `test_qr03_subset_version_survives_unrelated_library_documents`（200、match、recall 只含 A、追加 C 后 digest/结果字节不变）；B3 `execution.py::kb_expected` 已收敛为 `version_members`；B4 由 `test_r6_*` 两例（`KB_MEMBER_MISSING`、`KB_INDEX_NOT_READY`、注入无头 409 → `KB_REJECTED`，均断言 `!= KB_UNAUTHORIZED`）。N5 有硬证据：三条拒绝后 `_version_digest(kb_id,1)` 仍等于原 digest。N8：`version_members` 已统一到 detail(656)/rollback(672)/recall(843)/compare(868)/validate/execution。

**QR04（2+3+8）**：B1/B2 + P1–P3 由 `test_qr04_b1_b2_*`（409 形状、清单、action、行仍在、重复删除同码、detail/rollback 200、digest 与 recall 不变）与 `test_qr04_p1_p2_n3_*`（真删除、`_row_exists is None`、revision+1）；N4/N5 `test_qr04_n4_n5_*`；N6 `test_qr04_n6_revocation_still_blocks_retained_history`（404/404/404/403/`KB_UNAUTHORIZED`）；N7 `test_qr04_n7_*`（`KB_REVISION_CHANGED` 与 `KB_DOCUMENT_UNAVAILABLE` 两路，job failed、版本列表不变）。

**QR05（7+4+8）**：B1–B4/B6 由 `previewMismatch` 源码 + `rag-kb-preview-completeness.test.mjs` 9 例；B5 按 **R-1**（两侧皆全库）；B7 按 **R-2**（binding.uploads 判定）；P1–P3 PASS、**P4 NOT_COVERED（E4）**；N1–N8 全 PASS，N8 证据 = `RagKbIngestWizard.vue` 仅 1 处 `bindPreview`（88 行，`runPreview` 成功后）。

---

## 2. 是否放松：重点核对结果

| 核对点 | 结果 | 证据 |
|---|---|---|
| QR01 无快照是否真 422 | **是** | `validate_reference` agent None 分支 + `require_agent_snapshot`；`test_r4` 三条断言语义 |
| 伪造/空壳是否还能拿 public | **否** | 非 dict → INVALID；空壳 pending → REQUIRED；`stored` 空 config 属既有默认语义（见 I-08） |
| 预算上限是否已无 config 参数 | **是** | `retrieval_limit_of(agent: Any)` 只有 agent |
| QR03 完整性校验是否仍在 | **是** | `validate_reference` 末尾仍 `verify_version(row, await version_members(...))`；`verify_version` 比对 member set + documents/chunks/digest/chunking_version/embedding/vector_index/neural_index |
| `/match` 是否还显示 `KB_UNAUTHORIZED` | **否（除真撤权）** | 兜底 `KB_REJECTED`；完整性三码自带 header；真未授权仍 `KB_UNAUTHORIZED`（正确） |
| QR04 是否有"删成功后才破坏版本" | **否** | 引用检查在 `session.delete` 之前；拒绝路径不删行、只写 1 条审计 |
| 撤权后读旧版本是否仍被拒 | **是** | `authorized_kb` 未改；`test_qr04_n6` 断言 404/403 |
| QR05 是否删掉 guard 放行 | **否** | `wizardBlocked`/`wizardBuildGuard` 四条仍在（比基线多一条 mismatch 原因） |
| `document_count` 缺失是否判不可判定 | **是** | `server-document-set-missing`，向导提示"不能继续"；`parseKbPreview` 保留 null |
| QR02 迟到成功/错误是否都丢弃 | **是** | `kbFenced` 的 accepts 同时门控成功与 catch 分支 |
| 写 unknown 是否被当"未发生" | **否** | `createKbWriteLedger.abandonAll()` 转未知台账，页面警示"不自动重发 / 不当未发生 / 请原身份核对后收口" |

---

## 3. 父裁定 R-1..R-9 落实

| 裁定 | 判定 | 依据 |
|---|---|---|
| R-1 B5 同源 | PASS | 预览 `{chunking}`、建索引不带 `document_ids` → 两侧全库 |
| R-2 N4 序列化 | PASS | `binding.uploads !== wizardUploadsSignature` → `uploads-changed`；B4 由 `document_count` 放行 |
| R-3 跨标签页残差 | 按裁定记未覆盖 | 不改判据、不判 FAIL |
| R-4 无快照须拒 | PASS | 三处 422（REQUIRED/REQUIRED-empty/INVALID） |
| R-5 旧入口同源 | PASS | `rag_validation.py` KB 分支改调同一 resolver + 同一审计；legacy 单文档未动 |
| R-6 完整性码不得伪装 | PASS | `_integrity` 统一带 header；`load_version` 补 `KB_INDEX_NOT_READY`；match 兜底中性 |
| R-7 预算同源 + 伪造拒绝 | PASS | `retrieval_limit_of(agent)`；伪造走 A.1 拒绝 |
| R-8 工作台行为口径 | PASS（行为） | `clearAll` 置 `detail=null` → 卸载；`:key` 重建；组件文件未改（SHA=baseline） |
| R-9 Console 接线 | PASS（接线）/ 附带风险 | `rag_mounts` 仅 KB 路径塞 agent；`draft_service`/`main.publish`/`builder_rag_profiles` 全部接线；legacy 保持 `{config}` |

---

## 4. 问题清单

### 实质

**I-01（medium，跨服务，需父验证）— Console「新建版本 + KB 挂载」首次保存可能被 422 拦**
`draft_service.save_draft` 在做 `_write_draft` **之前**校验，且传入 `agent={agent_id: body.agent_id, version: body.version, config: body.config}`（**声明绑定**）；而 `kb.agent_snapshot` 对"声明但解析不到"的绑定抛 `KB_AGENT_SNAPSHOT_INVALID(422)`，新建版本行此刻尚未写入。
→ 首次保存（`expected_revision=0` 建档）若已带 KB 挂载会被拒；编辑既有 draft（行已存在、status=draft）不受影响。
→ **不构成 QR01 判据失败**：QR01-N6 明确要求"声明了绑定但查不到版本 → 拒绝"，runtime 行为符合判据。问题在 Console 侧声明绑定的时机。
→ `services/console-api` 测试目录中 `synthetic_rag_kb` **零命中**，该路径无测试覆盖。
→ 建议：父用真实 Console 路径验证；若确认，最小修复=首次保存不声明 `version` 绑定（只传 `config`，`source=pending`）或先建档再挂载。

**I-02（low）— QR04-N7 复核→提交极短竞态窗口（B1 自述风险②）**
复核用独立会话读已提交状态，但复核通过到提交之间仍有窗口（JSON 成员无法建外键，建外键需新表/迁移，父政策禁止）。若删除恰在该窗口提交，可能产生引用已删成员的版本行。
影响分析：该版本此后 detail/recall/validate/执行全部 `KB_MEMBER_MISSING` **fail-closed**（不会返回错误内容），但会留下一个永久不可用版本，并使该成员后续删除被 `KB_DOCUMENT_REFERENCED` 阻止（只能靠新建版本缓解）。属"留下卡住状态"而非"静默错误"。

### 表述 / 证据形态

- **I-05（low）** B1 报告 §1 表称 `test_rag_kb_v1.py`"未改动（与 HEAD 一致）"，A.0 表又列其 SHA `ff8c9ecd… → f8650c67…` 并称"契约变更适配" —— 同文两说，易被误读为"没改过测试"。
- **I-06（low）** B.0 表对 `kb_reindex.py` 写"本段前 = 本段后（diff 仅 12 行，故摘要相同纯属巧合）"：12 行 diff 不可能使 SHA-256 相同，该备注推理错误（文件确有新增竞态守卫，B3 已核）。
- **I-07（low，B3 自身工具局限）** 冻结静态探针 `probe-backend-baseline.py` 按 baseline 形态编写，重构后输出失真（如 QR04-B1 仍打印旧结论）。**B3 未将其作为 after 证据**，本次以源码审计 + 测试断言体 + 实跑为准；未写入任何 worktree 静态结果文件。
- **I-04（low）** `previewMismatch` 在无 `previewBinding` 时返回"匹配"，此时"删除上传"检测依赖绑定而不可用。产品内唯一预览生产者总是 `bindPreview`，故有界；B2 已把测试名改为显式披露。建议后续把"必须绑定"升为不变量。
- **I-08（low）** 已持久化 `config={}` 的 agent 版本仍按默认 public/echo 通过（空壳拒绝仅对 `source=='pending'`）。与 `execution.py` 默认语义一致，非放松；需父确认是否为期望语义。
- **I-09（low）** `GET .../mount-contract` 仍不做完整性重算（B1 §5.1 已披露）；不构成挂载授权，随后 `/validate` 会拒。不在 N8 清单内。

---

## 5. 闸门判定（对照冻结 gate_definition 六条件）

| # | 条件 | 状态 | 说明 |
|---|---|---|---|
| 1 | 五项全部单项通过 | **MET** | 五项均通过；唯一未覆盖项 QR05-P4 属 E4，闸门定义本已推迟 |
| 2 | B3 在修复后 SHA 上重跑探针并逐条翻转 | **MET（等价）** | 冻结静态探针不适用（I-07）；改以逐条源码定位 + 断言体审阅 + 40/1228 实跑完成等价核对，22/22 before_fail 确认翻转 |
| 3 | 7 条基线不变量仍成立 | **MET** | 执行期 `_kb_agent_constraints`、三处成员过滤、`verify_version` 逐项比对、未预览/未确认拒绝、切分变化失效、新增失效、11 块>limit 8 —— 全部复核仍在 |
| 4 | 无单边修复 | **MET** | QR04 引用必拒/未引用可删成对；QR05 放行与失效成对；QR01 放行与各拒绝码成对；QR03 子集放行与篡改拒绝成对 |
| 5 | 证据绑定 source SHA 与时间 | **PARTIAL** | 报告已列前后 SHA；但 kb_reindex 的 SHA 表述自相矛盾（I-06）、test 文件是否改动前后不一致（I-05）。**属可即时修正的形式项，不改变实现结论** |
| 6 | 账本记录 before/after SHA、步骤、原结果、修复摘要、证据路径、B3 结论 | **NOT_YET** | 账本 `phase=p1_in_progress_qr04`、`p1_gate.status=not_started`；需父采纳本报告后回写（B3 不改账本） |

### 判定

> **P1 闸门可开放 P2。最小阻塞项：无。**
> 条件 1/3/4 已满足；条件 2 以等价方式满足并如实披露工具局限；条件 5/6 为父侧即时可收口的形式项（修表述 + 回写账本）。

### 开放 P2 前建议一并收口（不阻塞开关）

1. **I-01**：验证真实 Console「新建 + 挂载」保存路径；若 422，按最小方案修（不声明未持久化的绑定）。
2. **I-03**：决定 QR04 是否补页面删除入口——否则页面级验收不含"删除策略"，QR04 只能停在 API 级证据。
3. **I-05 / I-06**：修正 B1 报告两处自相矛盾的证据表述。
4. 账本回写并把 `p1_gate.status` 置为可开状态。

### 明确不宣称

- 未宣称产品页面已验（E4 未做）；未宣称 Console 2882 / 前端 build 由 B3 复核；未宣称 QR06–QR08 有任何进展；未宣称 R2/平台整体完成。

---

## 6. 未覆盖项（必须带入最终统一验收）

1. **页面级 E4**：QR02/QR04/QR05 的真实产品页面操作（390 宽、键盘、DOM 级不可见性）。本报告不得被引用为"产品页已验"。
2. **跨标签页残差（R-3）**：预览→建索引之间跨标签页增删文档前端不可见。
3. **QR04 竞态极短窗口（I-02）**：无迁移前提下不可消除。
4. **`RagKbRecallWorkbench.vue` 文件内栅栏**：按 R-8 推迟到 QR06 随同文件修复一并收敛；当前以父级卸载 + `:key` 重建满足行为要求。
5. **Console 首保存 + KB 挂载真实链路（I-01）**：B3 未构造该场景，需父验证。
6. **Builder `AgentBuilder.vue` 的 KB 挂载区**（`fetchKbMatchItems`/`preflightKbMount`）未加身份栅栏（B2 §7.6 自述，不在 QR02 范围）。
7. **console-api 2882 passed / `npm run build`**：B3 未独立重跑。

---

## 7. 纪律声明

- 未修改生产代码（`services/**`、`apps/**` 零写入）、未改判据、未改他人证据与账本。
- 仅新增本报告两个文件；未写入 `docs/evidence/kb-quality-repair-20261113/b3-review/` 任何探针结果（避免与冻结静态探针的失真输出混淆，见 I-07）。
- 未提交/推送；未联网；未调用付费模型；无凭据输出。
