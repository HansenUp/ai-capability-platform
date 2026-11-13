# P0 selected工具完整生命周期链 验收报告（2026-11-11）

执行人：接任主agent B（primary）＋子agent B1产品/B2服务端/B3独立判据，父独占共享入口/迁移/全局账本/最终集成，单lane产品验收。范围：用户批准"推荐执行顺序"的第1批P0。

**结论：PASS_WITH_PARTIAL（API级有界链）**。selected 工具从配置到发布的**真实有界链已走通**，但**不构成完整生命周期**，也不构成完整R2/通用Builder。

## 1. 已验有界链（真实执行，非假数据）

场景 SEL-E2E-01c（冻结于 `docs/status/selected-full-chain-scenario-frozen-20261111.md`，含01b/01c两次技术性场景修订）。

| 步骤 | 结果 | 关键对象（证据 `docs/evidence/weekly-builder-delivery-20261113/selected-p0/parent-e2e-f/`） |
|---|---|---|
| 选中为仅gateway白名单工具 `ticket.get`/`ticket.search` | PASS | seeded draft rev1，`tools`+`quality_tools={policy:local-readonly-tools-v1}` |
| 准入（fresh 目录+PDP） | PASS | `GET .../selected-admission` **200 admitted**，executes_actions/quality_eligible=true，authorizes_actions=false，绑定 revision |
| 真实工具执行（broker） | PASS | `run_d56ba4cc7d9d479b833b`（ticket.get）、`run_2fdf90f2629349e0af70`（ticket.search），各含 `tool.requested→decision(allow)→executing→executed→result(ok)` 五阶段，completed |
| 固化/冻结/新回归/报告 | PASS | capture `e116cda9-ebbc-4c85-b342-f1fc3c4ae6fd` → dataset `f908c1b5-320c-4146-aa67-494bc576b20b` frozen → regression `78730fbf-7728-4509-b092-220ea641f39a` → 子Run `run_87e7cbd5dae6441eb765`（真实重执行）→ 报告 `quality:78730fbf…` **1/1**，`publish_eligible=true`，reasons=[] |
| 异人审批→预发布→放量 | PASS | bob(ADMIN) 经 `PUT /agents/{id}/admins` 分配 → 0% 预发布 rev2 → admin摘要与owner**完全一致(1/1/1)** → `PUT canary` **100% 首次 HTTP 200** → 终态 `published` / `revision 3` / `canary_percent=100` / `eval_run_ref` 绑定 / 重算 passed 1/1 |
| 全程卫生 | PASS | 27次HTTP全200/201，零重试，**模型派发0**，fixture与临时资源清理并验证 |

## 2. 阴性出口（四阴性，API级）

| 阴性 | 结果 | 说明 |
|---|---|---|
| 撤权 | PASS_WITH_CODE_DEVIATION | 准入/执行/发布三点位 403、attempt 保持 PREPARED、runs/ops 零副作用、对象 revision 保留；**code=UNAVAILABLE 而非 REVOKED**（fixture撤权为目录绑定删除；PDP deny→REVOKED 分支未验） |
| Schema漂移 | PASS_API_LEVEL | 409 SCHEMA_STALE，对象四字段/revision 保留，reset 后恢复 |
| CAS | PASS_API_LEVEL | 陈旧 revision 保存 409；发现"同内容保存幂等不进 revision"（既有行为） |
| unknown | PASS_API_LEVEL | 受控响应丢失→客户端 unknown→只读恢复 COMMITTED→acknowledge 收口；fixture 计数 +1 证明单次派发无重发 |

## 3. 本批发现并修复的两个真实产品缺陷

均**非夹具问题**，不带反证不敢称修复：

1. **质量固化绑定异源**（`tool_evidence.py`）
   - 症状：`POST /v1/quality/captures/preview` 恒 409 `tool quality execution catalog evidence unavailable`
   - 根因：执行装配用网关 `/capabilities` 权威目录（写 `context.assembled.quality_tools`），固化侧却用本地注册表 `LOCAL_TOOLS` 重算并要求完全相等，两侧 `spec_digest` 天生不同 → **任何网关可达环境下 selected 都无法固化**；isolated-quality 当年通过只因网关不可达回退本地
   - 修复：以 Run 冻结绑定为权威 + 网关可达时 fresh 复验（漂移即 409）+ 不可达保持原回退；6 新例 + 94 回归通过
2. **admin复核与owner报告不一致**（`tool_evidence.py`）
   - 症状：100% 放量被 409 `publish gate: formal quality policy unsupported` 阻断，admin 摘要 verified 0/1 vs owner 1/1
   - 根因：服务端无 principal 时重新推导工具证据
   - 修复：新增 `service_binding()` 复用报告中已固化可验证的 Run 冻结绑定（形状/覆盖/`_trace`/数据集摘要绑定）+ 目录 fresh 比较；证据缺失/篡改/Run不可核验/漂移仍拒绝。5 新例（回退旧语义时仅 parity 用例失败，实证缺陷） + 660 回归通过

另修正**一处误修**：早前"原因码透传"只改了 Runtime `api/draft_debug.py`，产品页面实际路径 `console_api/draft_debug_proxy.py` 仍吞码；已按B3指出纠正（12 新测试、console-api 2807 通过）。

## 4. 独立判定（B3，C-SEL-01..08）

分布：**3 PASS_API_LEVEL（03/04/07）、5 PARTIAL（01/02/05/06/08）、0 FAIL**。详见 `docs/evidence/weekly-builder-delivery-20261113/selected-p0/b3-final-verdict.json`。

## 5. 未验/不宣称（必须单列）

| 缺口 | 性质 |
|---|---|
| C-SEL-01 页面三态卡显式选择 selected + 人工保存 + 双入口同revision/full4 | 本批对象由夹具预置；三态卡目前是 `config.tools` 非空的只读推导态，**页面未验** |
| C-SEL-02 已发布 selected 版本的**正式 Run 派发**与**回归子 Run** 未接准入（撤权后仍会建 Run，仅 broker 逐调用拒绝）；准入受 `RUNTIME_SELECTED_ADMISSION` 开关**默认关闭** | 安全范围缺口 |
| C-SEL-05 页面放量操作（API级已验100%） | 页面级未验 |
| C-SEL-06 PDP deny→REVOKED 分支、撤权后冻结证据 ACK 投影、历史执行不回写 | 未验 |
| C-SEL-08 回执缺 `execution_kind/dispatch_state/continuation_available`；恢复为对 COMMITTED attempt 的只读 GET，**非 CAS/Run 租约续跑** | 未达 API 档 |
| C-SEL-04 仅固化 `ticket.get`，`ticket.search` 执行但未纳入固化 | 覆盖不全 |
| 页面级全部阴性出口（409/403 文案与焦点） | 未验 |

不宣称：完整 selected 生命周期、完整 R2、自然语言 Agent、通用工具执行质量、生产可用性。

## 6. 固定候选与披露

- **候选13**：PASS，2248 文件，archive sha256 `5d246…`（详见 `fixed-candidate-13/SUMMARY.md`）；1402 Python passed/2 skipped/9 warnings + 254 Node；冷迁移 runtime 0023 / console 0018；SDK/双端 types+build 通过；漂移 0；临时资源清理
- **候选13b（最终权威）**：PASS。`fixed-candidate-13b/`，archive sha256 `bd591c545608d4494a4d003b3fac3b278bc53e467541455ff076ebcc42415ff0`，**2249 文件**；冻结范围 1402 Python passed/2 skipped/9 warnings + 254 Node passed；冷迁移 runtime 0023 / console 0018；sdk-web 19 + console-web 231 + portal-web 90 构建全 exit 0；解包哈希 2249/2249 匹配、漂移 0、临时资源清理
  - 补充隔离验证（单列不并入冻结计数）：Python **55 passed**（selected_admission_v1 16、quality_binding_authority 6、admin_report_parity 5、console selected_admission 16、draft_debug_proxy_code_passthrough 12）、Node `selected-admission.test.mjs` **9 pass**
  - vs 候选13：新增1（透传测试）/修改3（draft_debug_proxy.py 产品源码+2交付文档）/删除0；vs 候选12：+15/~18/-0
  - 确定性打包（uid/gid=0、mtime=0、gzip mtime=0、FNAME 固定），归档/inventory 自校验通过
- 冻结范围说明：`verify_weekly_builder_candidate.py` 选中范围**不含**本批新增 30 项准入测试 → 另做归档隔离补充验证（单项计数，不并入冻结计数）
- **既有失败披露**：`services/runtime/tests/test_builder_public_semantic_matrix_independent_c.py` 9 failed/21 passed，与 `builder_tool_declarations_v1.py` 相对候选12 **drift=0**，属候选12 既有（verifier 当年未选中该文件），非本批引入

## 7. 边界与卫生

仅本地合成；模型派发 0；不接真实业务/付费/生产/通知；**未提交推送**；未改质量阈值与判据；旧验收/旧失败原样保留。

## 8. 下一片建议（P1，按依赖排序）

1. C-SEL-01 页面三态卡显式选择+人工保存+双入口同revision/full4（UI）
2. C-SEL-02 正式 Run 派发与回归子 Run 接入准入 + 开关默认策略确定（安全）
3. C-SEL-08 协议字段（execution_kind/dispatch_state/continuation_available）+ 真续跑语义
4. C-SEL-05/06 页面级放量与撤权出口、PDP deny 分支
5. C-SEL-04 ticket.search 纳入固化覆盖
