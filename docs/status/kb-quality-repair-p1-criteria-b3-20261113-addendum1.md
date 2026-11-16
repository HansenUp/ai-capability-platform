# P1 判据 v1 附属说明（sidecar 1）— 冲突裁定与预读记录

日期：2026-11-13 15:40（Asia/Shanghai）。主判据：`kb-quality-repair-p1-criteria-b3-20261113.{json,md}`（**v1 原样保留，未改写**）。
本文件只记录 **v1 与父政策/工作区实现之间的冲突裁定** 与 **预读情报**；不修改 v1 任何断言条目，不改任何生产代码。

---

## C1 · QR01-P3 与父政策冲突（B3 自身判据缺陷，需按本 sidecar 解释）

- **v1 原文**：`QR01-P3`「不含 `data_class`/`tools` 键的纯引用 config 仍 200」。
- **冲突**：父政策 `qr01_agent_authority` 明确「缺失快照不得降级为跳过风险检查」。按政策，**没有 agent 绑定**的预检请求必须**拒绝**；v1 P3 却要求它 200，等于要求保留“无需快照也能过”的旧契约。两者不可同时成立。
- **裁定（B3 侧解释，v1 条目保留供审）**：P3 的真实意图是「**不得把默认语义变成“未知即拒绝”**」，与“必须携带快照”并存。因此：
  - `QR01-P3'`（替代读法）：**携带有效 agent 快照**且 config 不含 `data_class`/`tools` 键 → 200（默认 public + `["echo"]` 语义保留，不得因修复把缺键视为非法）。
  - `QR01-P5`（新增，原 `QR01-N6` 的 HTTP 级正例化）：**不带 agent 绑定**的 `/v1/rag/kb/validate` → 拒绝（`KB_AGENT_SNAPSHOT_REQUIRED` 一类稳定码），不得 200。
- **为何这不算“为迎合实现而改判据”**：冲突源自政策文本本身（缺失快照必须拒绝 vs 无快照仍 200），与实现无关；B3 是在核对工作区实现时**发现**自己写错，而非按实现改写要求。v1 条目一字未改，改法以 sidecar 单列，可审计。
- **对既有测试的影响**：`services/runtime/tests/test_rag_kb_v1.py::test_contract_and_validate_and_match_denials` 原按纯引用 config 断言 200。该契约变更必须显式更新测试，**不得**通过删除 200 断言来“变绿”。B3 已核该处 diff：B1 是**新增** `agent` 快照参数并保留原断言语义（预算上限改由快照提供），未发现弱化断言。见 §R2。

---

## C2 · QR01 旧入口仍未同源（预读，待父定范围）

- 事实（工作区 15:35 读取）：`services/runtime/src/runtime/api/rag_validation.py` **未被修改**，其 KB 分派仍是
  `kb.validate_reference(session, principal, body.config)`（**不带 agent**）。
- 后果：任何持令牌方 POST `/v1/rag/validate` 且 body.config 只含 `synthetic_rag_kb`（不含 `synthetic_rag`）时，仍走**无快照**的旧路径；若该路径未随 `validate_reference` 的新强制（`KB_AGENT_SNAPSHOT_REQUIRED`）一起收紧，则“同一配置在 `/v1/rag/kb/validate` 被拒、在 `/v1/rag/validate` 通过”的门禁不同源仍然存在。
- 判据依据：`QR01-B2`（v1 已冻结此条，要求两个入口同源）。
- 需父裁定：console-api 目前只把 `synthetic_rag_kb` 配置路由到 `/v1/rag/kb/validate`（`rag_mounts._validate_kb_config`），故该旧入口不影响正常保存链；但它仍是**可直接调用的预检入口**。请父明确：本批是否要求旧入口同源（判据按“要求”冻结），若判定“旧入口不在本批范围”，则需在账本显式记录范围豁免，并同步把 `QR01-B2` 标为 out-of-scope 而不是“通过”。

---

## R1 · 预读：B2 QR05（仅情报，非闸门结论）

- 工作区 `rag-kb.ts` 已含 `previewBinding/bindPreview/previewMismatch` 与 `document_count`；`tests/rag-kb-preview-completeness.test.mjs` 9/9 绿。
- B3 用**保留绑定**（组件仅在 `runPreview` 建立绑定一次）语义重跑 v1 的 QR05 行为断言：B1/B2/B3/B4 与 N1–N5 全部通过。
- **风险点（v1 `QR05-N8` 已冻结）**：若实现允许在渲染/参数变化时按当前状态**重算绑定**，则「移除一个已上传文档」会重新被判有效（B3 实测该路径返回 true）。闸门复核时必须确认绑定只在收到新服务端预览时建立。

## R2 · 预读：B1 后端切片（仅情报，非闸门结论）

- 工作区 `kb.py` / `rag_kb_v1.py` 已被修改（`validate` 现取 `agent` 快照：`_snapshot_or_reject` → `agent_snapshot(..., pending_config=body.config)`；无快照交由 `validate_reference` 以稳定码拒绝）。
- B3 的 baseline 探针此时点报告 `QR01-B1` 已转 PASS；`QR01-B2`（旧入口）、`QR01-B4`、`QR03-B4`、`QR04-B1` 仍为 FAIL 形态。
- **已丢弃**：该次 worktree 运行的 `probe-backend.worktree.result.json` 已删除（未作为证据保留），避免被误当成 after 结论。
- **注意**：v1 探针是按 baseline 源码形态编写的；源码形态变化后需**重新派生**断言取点，当前 worktree 模式的数字**不能**作为闸门证据。正式结论需 B3 在作者声明完成后的修复后 SHA 上重新派生并重跑。

---

## 不变项（本 sidecar 未改动任何一条）

- QR01 反例 N1–N8、QR02 全部、QR03 全部、QR04 全部、QR05 全部断言与不变量，保持 v1 原样。
- P1 闸门定义（v1 §6 / JSON `gate_definition`）不变；仅 C1 使 `P3` 的读法收窄、并增补 `P5`（属政策推导，不放松任何要求）。
