# F3批重启交接包（2026-11-13，父产出）

用途：F3批 B3 判据已冻结、B1 仅交切片0设计、B2 未启动（额度到限 1310，重置 2026-11-17T10:16:27+08:00）。本文件让额度恢复后**不重新摸底、不重跑判据**，三路可直接按此开工。

## 1. 当前交付状态（已核实）

| 路 | 状态 | 产出 |
|---|---|---|
| B3 | **done** | `docs/status/capability-factory-f3-criteria-b3-20261113.{json,md}`（10组×5=50判据+43反例+组级pass_tier_rules，`FROZEN_UNISSUED`）；`docs/status/capability-catalog-c-cap03-07-rejudgment-addendum-20261113.{json,md}`（C-CAP-03/07 → **PASS_API_LEVEL**） |
| B1 | 仅切片0 | `docs/evidence/.../capability-factory-f3/b1-product-design.md`（12901B：组件/挂点/adapter单点/占位端点/纯函数层/反例锚点） |
| B2 | **未产出** | 无（连切片0设计也无） |
| 父 | 预研完成 | 本文件 §3 |

**父审签结论**（已执行）：B3 判据结构完整且未放松安全属性；C-CAP 改判依据独立核实成立（`parent-e2e/api/s12-03-run-events.json` 真实含 `local-synthetic-kb-search-v1`/`index_digest`/`rag.retrieved`/抽取式 `model.response`；s1-01..11、s09-05..12 文件存在）。判据**未被消费**，续用不构成重投。

## 2. 判据消费方式（三路必读）

- 判据文件已 FROZEN，**不得改写**；实现若与判据冲突→改实现或留 PARTIAL，不改判据
- 10 组：F3-MCP-01..07（5组）+ F3-SKL-01..03（3组），每组 5 条 + 4–6 条反例
- 组级 `pass_tier_rules` 定义 PASS_PRODUCT / PASS_API_LEVEL / PARTIAL / FAIL 边界；**必备反例命中即 FAIL**
- 父预裁决 Q1–Q6 + B3 新增裁决 R1–R6 全部适用（重点：R1 test标记服务端强制且接收侧可核验；R2 probe 可变健康字段 vs schema 快照两层分离；R4 测试台不是 Run 不创建 Run/RunEvent/ToolOperation；R5 迁移编号/宿主链不固化、只固化"不可变版本表+纯增量+父审批"三属性；R6 漂移两处各证）

## 3. 父侧预研：精确接线点（B2 直接用，均已 Read 核实）

| 事项 | file:line / 事实 |
|---|---|
| 真实网关执行通道**已存在于产品代码** | `services/runtime/src/runtime/loop/toolbroker.py:129` `if settings.tool_dispatch == "gateway" and tool.capability_id and tool.name not in LOCAL_ONLY_TOOLS:` → 经网关 `/invoke` 分发，携终端用户令牌换 OBO；写类非 dry_run 遇 5xx/无状态码→`GatewayToolError`（未知结果对账路径 D61） |
| 该通道默认未开的原因 | 仅 fixture profile 设 `TOOL_DISPATCH=local`（C批 blocker 的真实成因）。**F3 测试台/E2E 只需在夹具开 `TOOL_DISPATCH=gateway` + 本地回环 MCP server，无需新执行器** |
| Schema 拉取已存在可复用 | `services/capability-gateway/src/capability_gateway/connectors.py: fetch_manifest(cv)` → mcp `tools/list`（或 REST `/healthz`+`/tools`）；另有 `manifest_hash` 规范化 sha256、`check_tools`、`require_compliant_tool`（drift 409 语义）、`manifest_drift` |
| 网关连接器端点（现状 5 个） | `POST/GET /mcp/servers`、`GET /mcp/servers/{name}`、`PUT /mcp/servers/{name}/versions/{version}`、`POST /mcp/servers/{name}/probe`（connectors.py）→ F3 新增 sync/review 端点同文件族 |
| `supports_dry_run` **已存在**（更正） | `registry.py:31-32` 与 `db.CapabilityRow` 已有 `supports_dry_run`/`requires_idempotency_key`；本文件初版称"尚不存在"是 grep 方式导致的误述，已由 2026-11-13 实现核实并更正（无需迁移新字段） |
| 两条 Alembic 链 | 网关链 `cg_alembic_version`（0001-0003）与 runtime 链（..0024）独立；B3-R5 允许快照表落在任一链，父审批执行 |
| 目录/能力状态域 | `registry.py` status=draft/published/retired（无审核态）→ 快照版本行独立，**不改 status 域**（Q2） |
| Console 转发模式 | `capability_catalog_proxy_v1.py`（C批四组转发）+ `gateway_client.py`（admin 令牌注入）→ F3 转发沿用 |

## 4. B2 待做切片（额度恢复后开工）

**切片0**：`docs/evidence/.../capability-factory-f3/b2-server-design.md`（接线点+端点清单+迁移表设计+权限模型；可大量引用本文件 §3 以省时）
**切片1 Schema 同步/快照/diff/评审**：
- 迁移（纯增量、不可变版本行只插不改）：schema 快照表 `{connector, version, tools_json, tools_digest, source='sync', created_at, status}` + 评审动作表（confirm/reject、评审人、expected_sync_id、时间）；能力定义新增 `supports_dry_run`（或等价声明字段）
- 端点：`POST /mcp/servers/{name}/schema-sync`（复用 fetch_manifest 真实拉取→pending 快照+diff）、`GET .../schema-sync`、`POST .../schema-sync/review`（confirm→published 新 schema_version 更新能力 input_schema；reject→保持旧版）
- 漂移两处各证（R6）：invoke 侧复用 `require_compliant_tool` manifest_drift 409；准入侧新 schema_version 后旧 digest→SCHEMA_STALE
**切片2 调用测试台**：`POST /capabilities/{cid}/invoke-test`（真实 transport 到回环 server、tools/call≥1、耗时、原始+脱敏两视图、审计引用；服务端强制 test invocation 标记（header/字段）；write 级无 dry_run 声明→409+留痕；**不创建 Run/RunEvent/ToolOperation**）
**切片3 Skill 沙箱**：`POST /skills/{name}/versions/{v}/sandbox-run`（隔离执行声明样例→observation；append-only sandbox 审计对象；**S9 状态机零改动**）
**切片4 Console 转发**：以上端点的 Console 转发（照 `capability_catalog_proxy_v1.py` 模式；admin 令牌仅服务端注入）
**每切片**：定向测试绿（**从仓库根目录**跑：`.venv/bin/python -m pytest <paths> -q`，子目录 cwd 会环境错乱）+ 记录进 `b2-implementation.md`

## 5. B1 待做切片（切片0已完成，直接接）

按 `b1-product-design.md` 执行：①`CapabilitySchemaReview.vue`（diff三分类+参数级对比+确认/拒绝+漂移可视）②`CapabilityInvokeBench.vue`（Schema→表单→真实调用→原始/脱敏+耗时+审计；write级 dry_run 必选声明）③`SkillSandboxTryrun.vue`（试跑观测，如实区分不进 S9）④C批顺手项（目录页撤权动作 + 准入 code 可见）⑤adapter 单点 `src/capability-f3.ts`（B2 契约未出用 `TODO(B2-contract)` 占位，**不写死假数据**）
**门控**：开工前 B2 端点形状未定→仍可先用占位实现纯函数层+组件+tests（B1 slice0 已设计好这批不变量）；B2 终稿后只回改 adapter 单点。

## 6. 父待办（F3 收口）

迁移审批执行（冷迁移自验）→ 共享接线（main.py 路由注册等 B2 交父点）→ 单 lane E2E（Schema 同步→diff→评审→生效/漂移拒绝；测试台真实调用回环 server 含 `TOOL_DISPATCH=gateway`；沙箱试跑；**Skill 真实全链解锁 C-CAP-02 高档/05/08**）→ B3 终局判定 → 候选17（对标 16：`6dca5abb…`，2286 文件）→ 全局回写（账本 F3/§55/PROJECT_STATUS/project-state）。

## 7. 边界与纪律（不变）

仅本地合成；真实 HTTP 仅回环；不真实业务/付费/生产/通知；**不提交推送**；不降判据；密钥仅进程内；夹具只初始化不代办业务步骤；.vue 长行 grep 用 python 字节搜索；候选16 及既有证据不篡改。
