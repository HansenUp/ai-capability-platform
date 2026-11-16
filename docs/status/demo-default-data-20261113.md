# 本地默认数据与可用入口（2026-11-13）

面向"打开页面就能看到 MCP/知识库/Skill 并真的跑一次 Agent"的本地合成修复。全部为本地合成环境、真实后端进程与持久化；未接真实业务、未付费、未提交推送。

## 1. 起点症状（用户反馈）

1. Agent 市场里"没有一个可用的 agent"：Console 显示已发布，Runtime 不认（`NOT_FOUND: has no published version`）。
2. 能力目录 / Skill / 知识库没有任何列表。
3. 内置 Agent 看不到"怎么建的"。
4. 没有可真实使用的入口（各页面要求手工粘贴 JWT）。

## 2. 根因（逐条，均已复现）

| # | 症状 | 根因 | 归属 |
|---|---|---|---|
| R1 | Console → 网关全部 502 | Console 用 `CONSOLE_OIDC_TOKEN_URL` 换服务令牌，夹具内 `idp.test` 不可达；网关本身是 `GATEWAY_ENV=dev`（按终端用户令牌鉴权），根本不需要服务令牌 | fixture 接线 |
| R2 | 已发布 Agent 运行时 404 | 0% 预发布的 canary 白名单写成了 `alice`，而 Runtime 的 `principal.subject` 是 `human:alice`；白名单不命中即按"不存在"处理 | 造数脚本 |
| R3 | 示例 Agent 运行 `KB_VERSION_RETIRED` | 重复造数会重建索引版本，旧版被置 retired，已发布版本冻结的引用随即失效 | 造数脚本 |
| R4 | 能力条目永远读不到 | 页面发无参数 `GET /capabilities`；该端点契约上是**按 Agent 的第一级发现投影**，`subject`+`agent` 必填（422） | 前端 |
| R5 | 能力条目响应解析失败 | 发现投影的权威信封是 `{subject,agent,tools:[…]}`，页面按 `{items:[…]}` 解析 | 前端 |
| R6 | Skill 目录恒空（目录页与审核页各一处） | Console 转发 `GET /skills` 返回 `{items:[…]}`，两处解析只接受裸数组 | 前端 |
| R7 | 知识库目录恒空/恒失败 | 目录页读 legacy `/v1/rag/documents`，并强制令牌主体等于 `human:<Console 用户>`（Console 操作者头是开发态身份，与令牌主体本是两件事） | 前端 |
| R8 | 每个入口都要手贴 JWT | 隔离演示身份（`/__demo/info` + `DemoToolbar`）只存在于 readonly demo 启动器；本 profile 既没开 `VITE_ISOLATED_DEMO`，页面也没消费 `demoContextKey` | 启动器 + 前端 |
| R9 | 能力目录/试跑台的所有**写**动作一律 422 `invalid catalog query` | `gateway-catalog.ts` / `capability-f3.ts` 用 `JSON.stringify` 传字符串 body 却没带 `Content-Type`，fetch 默认 `text/plain`，FastAPI 按"缺 JSON body"判 422（读请求不受影响，所以只坏写） | 前端 |

## 3. 修复

- `services/console-api/.../gateway_client.py`：新增 `CONSOLE_GATEWAY_TOKEN_URL` 覆盖（为空即关闭服务令牌换取）；`scripts/verify_s12_workbench.py` 在指向外部 dev 网关时显式置空。**不放宽任何鉴权**：网关仍按终端用户令牌鉴权与授权。
- `scripts/seed_demo_capabilities.py`：白名单用 `human:alice`；已有 active 索引版本则复用（不再 retire 旧版）；已发布版本不可变时自动建下一版本（`expected_revision=0`）；新增 6 条能力绑定（core=两个只读工具，discoverable=写工具）。
- 前端：能力目录工具 Tab 增加"发现主体 + 目标 Agent"并按 `tools` 信封解析（新增 `fetchAgentVisibleTools`，与 C-CAP-05 的 `fetchCapabilityCatalog` 解耦）；Skill 目录（目录页 + 审核页）接受 `{items}` 并支持压平的 `scan` 摘要；知识库 Tab 改读 R-KB 库存 `GET /v1/rag/kb/kbs`。
- 两个客户端适配器（`gateway-catalog.ts` 的 `writeJson`、`capability-f3.ts` 的 `f3Write`）在带 body 时显式送 `Content-Type: application/json`；这是 R9 的修复，覆盖 MCP 注册/能力 upsert/绑定/撤权/Schema 评审/试跑。已页面实测：试跑 200 且审计落库、绑定返回「已绑定 …（core）」。
- 隔离演示身份：`scripts/start_r2_governed_replay_fixture.mjs` 开 `VITE_ISOLATED_DEMO=1` 并提供 `GET /__demo/info`（只回环、no-store、窗口 ≤30 分钟）；新增 `src/demo-token.ts`（`useDemoTokens`）把显式选择的演示主体令牌预填到调试台/目录页/知识库页/Skill 页的令牌字段——只填空字段，用户手填不覆盖，仍需点各页自己的"应用身份/核验"，令牌只在内存。

## 4. 页面级实测（真实 backend + 真实进程）

| 路径 | 观察 |
|---|---|
| `/manage/agents` | 5 个 Agent；`demo-support-assistant` / `demo-knowledge-qa` 已发布 0% |
| `/manage/debug?agent=demo-support-assistant` | 演示主体 Alice → 令牌自动预填 → 应用身份 → 登记 Run → 确认执行 → 本人确认收口 → 读 Run：`run.created → context.assembled → rag.retrieved → model.request → model.response → run.done`，最终 `completed`，回答为知识库原文摘录（证据：`debug-run-trace.png`） |
| `/manage/builder?agent=…&version=1` | "已复制发布快照，请填写新版本"，展示人设/模型/工具/挂载计数——内置 Agent 的配置可查看 |
| `/manage/capabilities` 工具 Tab | 填 `human:alice` + `demo-support-assistant` → `ticket.get`、`ticket.search`（该 Agent 的 core 绑定投影） |
| `/manage/capabilities` Skill Tab | `ticket-summarizer@1.0.0 · scanned · 通过 0 项 · 规则 2026.10-1` |
| `/manage/capabilities` 知识库 Tab | `售后政策知识库（示例）· ready · 2 文档 · v1 · 挂载 Agent 2` |
| `/manage/knowledge` | 预填令牌 → 应用身份 → 读取 KB 列表：同一知识库 2 文档 / v1 / 挂载 2（证据：`kb-list.png`） |
| `/manage/skills` | `ticket-summarizer@1.0.0 · scanned · 通过 · 提交人 human:alice` |
| `/manage/capabilities` 试跑台 | `ticket.search` + `{"q":"退款"}` → `成功（HTTP 200 · 65 ms）`，`test_invocation 已附加`，审计 `ce7d516c80` |
| `/manage/capabilities` 绑定授权 | 详情 → 绑定 `demo-support-assistant` → 「已绑定 … → cap.ticket.get（core）」 |

Seed 结果：MCP `ticket-mcp`（active/up，manifest 4 工具）+ 3 条能力；KB MiniLM 384d 真实索引（2 文档，digest `33befd4e…`）；Skill 包真实沙箱执行（`mode=code`，stdout 摘要 JSON）；2 个已发布 Agent。

## 5. 回归

- `apps/console-web`：`vue-tsc --noEmit` 通过；`node --test tests/*.test.mjs` 1237 → 新增 1 条后 1238 全通过（含新增 `fetchAgentVisibleTools` 三反例）。
- `services/console-api`：`pytest -k "gateway or skill or catalog"` 248 passed / 1 skipped。
- 已知基线（非本批引入，未改判）：`services/console-api/tests/test_builder_multiturn_v24_service.py`、`v25` 需 `services/runtime/tests` 在 `PYTHONPATH` 才能收集（直接从仓库根跑会 `ModuleNotFoundError`）。

## 6. 明确未做到（不得当已实现）

1. **Agent 运行用的是夹具的合成适配器**（`local-synthetic-extractive-v1`，回答是检索原文摘录），不是 `.env.local` 的远端 Qwen3.8-27B；真实推理只接在显式验证（semantic/embedding）路径。要让 Run 走真实模型需另起一批（模型的 Run 侧接线 + 计费/配额边界），不在本次"默认数据可用"范围。
2. 演示身份在**整页刷新后需要重新选择主体**（设计上只在内存、不持久化，且切换主体会卸载旧数据）。
3. 能力目录的"工具"Tab 是**按 Agent 的发现投影**，不是全库清单；全库登记仍走下方 upsert 表单。
4. 0% 预发布版本仍需白名单主体且需显式指定版本；未做正式评测前不会放量。
