# 本地演示环境操作指南（默认数据 + 可用入口）

日期：2026-11-13 · 范围：**仅本地合成环境**。不接真实业务、不接付费模型、不生产部署、不正式通知。

本指南对应 `docs/status/demo-default-data-20261113.md` 的修复结果：示例 Agent 可真实运行、能力目录/Skill/知识库三个列表可读、内置 Agent 配置可查看、演示身份免手贴 JWT。

---

## 0. 前置条件（一次性）

| 项 | 要求 | 检查 |
|---|---|---|
| Python 虚拟环境 | 仓库根 `.venv`（含 runtime/console/gateway/policy 依赖） | `.venv/bin/python -c "import httpx,fastapi"` |
| Node | ≥ 20（vite/launcher） | `node -v` |
| 本地 RAG 模型 | `.local/rag-models/`（MiniLM 384d + reranker） | `ls .local/rag-models` |
| 远端模型配置 | `.env.local`（Qwen3.8-27B / Embedding-8B / Reranker-8B） | **只需存在**；密钥只在进程环境，勿写进源码/文档/日志 |
| 端口 | 8082 能力网关、8083 策略、8091 工单 MCP、另加两个随机端口（web/runtime/console） | `lsof -nP -iTCP:8082 -iTCP:8083 -iTCP:8091 -sTCP:LISTEN` 应为空 |

> 三个服务（8082/8083/8091）必须用**同一个 shell 会话或各自 nohup**启动；全部绑定 `127.0.0.1`。

---

## 1. 启动顺序（严格按此顺序）

在**仓库根目录**执行。

### 1.1 工单 MCP server（8091）

```bash
PYTHONPATH=mcp-servers/template/src:mcp-servers/ticket/src \
MCP_TICKET_DEV_AUTH=true \
nohup .venv/bin/python -m uvicorn mcp_ticket.main:app \
  --host 127.0.0.1 --port 8091 --log-level warning > /tmp/mcp-ticket.log 2>&1 &
```

- `MCP_TICKET_DEV_AUTH=true` 是**开发态专用**：接受网关转发来的 `X-AI-Dev-*` 身份头。生产必须走 JWKS 验签，别照抄。
- 自检：`curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8091/healthz` → `200`。

### 1.2 策略服务（8083）

```bash
PYTHONPATH=services/policy/src POLICY_ENGINE=baseline \
nohup .venv/bin/python -m uvicorn policy_service.main:app \
  --host 127.0.0.1 --port 8083 --log-level warning > /tmp/policy.log 2>&1 &
```

- `POLICY_ENGINE=baseline` 是内置基线策略（仅非生产允许）。要跑 Cedar 规则就改用 `POLICY_ENGINE=cedar` 并另起 `services/policy/cedar-engine`（8203/8183），否则每次判定都是 `policy_unavailable`。
- 自检：`curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8083/healthz` → `200`。

### 1.3 能力网关（8082）

```bash
PYTHONPATH=services/capability-gateway/src \
CATALOG_BACKEND=mysql \
GATEWAY_DATABASE_URL=sqlite+aiosqlite:////tmp/kbq-page/gw/catalog.db \
GATEWAY_ENV=dev \
GATEWAY_ADMIN_TOKEN=<你的本地管理令牌> \
GATEWAY_PROBE_INTERVAL_S=3600 \
POLICY_URL=http://127.0.0.1:8083 \
nohup .venv/bin/python -m uvicorn capability_gateway.main:app \
  --host 127.0.0.1 --port 8082 --log-level warning > /tmp/gateway.log 2>&1 &
```

- `GATEWAY_ADMIN_TOKEN` 只在进程环境；**同一值**要传给下一步的 fixture（`CONSOLE_GATEWAY_ADMIN_TOKEN` / `GATEWAY_ADMIN_TOKEN`），否则 MCP 注册/绑定等管理动作 403。
- 目录库落在 sqlite 文件，重启不丢。
- 自检：`curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8082/healthz` → `200`。

### 1.4 主夹具 + 前端（web/runtime/console 三进程合一）

```bash
set -a && . ./.env.local && set +a   # 远端模型配置进进程环境（不外泄）
R2_DISABLE_CONSOLE_CLOSEOUT=1 \
R2_FIXTURE_LIFETIME_SECONDS=7200 \
R2_EGRESS_EXTRA=http://127.0.0.1:8082 \
CONSOLE_GATEWAY_URL=http://127.0.0.1:8082 \
CONSOLE_GATEWAY_ADMIN_TOKEN=<同 GATEWAY_ADMIN_TOKEN> \
GATEWAY_ADMIN_TOKEN=<同 GATEWAY_ADMIN_TOKEN> \
R2_GOVERNED_REPLAY_INFO=/tmp/kbq-page/env.json \
nohup node scripts/start_r2_governed_replay_fixture.mjs > /tmp/fixture.log 2>&1 &
```

等待就绪（约 40–60 秒，会打印一行 `R2_GOVERNED_REPLAY_READY http://127.0.0.1:<port>`）：

```bash
tail -2 /tmp/fixture.log
.venv/bin/python -c "
import json;e=json.load(open('/tmp/kbq-page/env.json'))
print({k:e[k] for k in ('url','runtime','console')})
json.dump({k:e[k] for k in ('url','runtime','console','tokens')},open('/tmp/kbq-page/env-s.json','w'))
"
```

- `url` 就是**浏览器地址**；`tokens` 指向夹具签发的合成 JWT 文件（临时目录，重启即换）。
- 关键点：`CONSOLE_GATEWAY_URL` 一旦设置，夹具会把 Console→网关的服务令牌换取显式关掉（dev 网关按终端用户令牌鉴权），这就是之前 502 的修复。

### 1.5 造默认数据（MCP + 能力 + 绑定 + 知识库 + Skill + 示例 Agent）

```bash
.venv/bin/python scripts/seed_demo_capabilities.py \
  --env /tmp/kbq-page/env-s.json \
  --gateway http://127.0.0.1:8082 \
  --gateway-admin <同 GATEWAY_ADMIN_TOKEN>
```

预期（幂等，可重复执行）：

| 段 | 期望 |
|---|---|
| `mcp_register` | `201`（重复执行 `409` = 已存在，正常） |
| `capabilities` | `ticket.search` / `ticket.get` / `ticket.close_batch` 各 `201`（重复 `409`） |
| `bindings` | 6 条 `200`（两 Agent × {core: search/get, discoverable: close_batch}） |
| `kb` | `build_status: 201`，`embedding.source=local-pretrained-minilm384`，`chunk_count>0`（重复执行显示 `reused-active`） |
| `skill.upload` | `409 version_exists`（已存在）或 `201`；`skill.sandbox.mode=code` 且 stdout 有摘要 JSON |
| `agents` | 两个 Agent `create 201 → publish 200`；重复执行显示 `already-pinned` |

> 造数脚本只调**产品 API**，不直写数据库；它不会替你在页面上点业务步骤。

---

## 2. 打开页面与身份（每个刷新后的页面都要做一次）

浏览器打开 `/tmp/kbq-page/env.json` 里的 `url`，例如 `http://127.0.0.1:55812/manage/agents`。

页面顶部黄色条 **「隔离演示 · 模拟模型与工具 · 非生产」** 就是身份入口：

1. 「演示测试主体」选 **Alice：发起／补充输入**。
2. 各页的令牌输入框会**自动预填** Alice 的令牌（页面内存，不写浏览器存储）。
3. **仍需点该页自己的按钮**：调试台「应用身份并清空旧数据」、知识库「应用知识库身份」、目录页「读取…」。这是刻意的：预填不等于应用身份。

注意：

- 整页刷新后主体回到「未选择」→ 令牌清空，需要重选一次。
- 演示身份窗口最长 29 分钟；到期后点「重读隔离演示信息」即可续（令牌本身有效期约 2 小时）。
- 切主体会**卸载当前页数据并重建视图**（Alice ↔ Bob 不会串数据）。

---

## 3. 逐场景操作

### 3.1 看内置 Agent 是"怎么建的"

`/manage/agents` → 找到 `demo-support-assistant` → 操作列点 **「复制新版本」**。

- 页面提示「已复制发布快照，请填写新版本」，原发布版本不受影响。
- 四步：`1 基础信息` → `2 人设与模型` → `3 能力配置` → `4 发布范围`；右侧「实时配置预览」显示人设原文、`default-chat`、工具/Skill 计数、知识挂载计数。
- 这里只是**看和改草稿**，不会自动发布。
- 只想核对而不复制：点同行的 **「只读预检」**（`/manage/debug-preflight?agent=…&version=…`）。

### 3.2 真实跑一次 Agent（调试台）

`/manage/agents` → `demo-support-assistant` 行 → **「试跑已发布版」**，或直接开 `/manage/debug?agent=demo-support-assistant`。

顺序（每一步都有对应的服务端事实）：

1. 演示主体选 Alice → 「用户访问令牌」已预填。
2. 点 **「应用身份并清空旧数据」** → 出现「验签身份与账本读取完成」，并显示 `default / human:alice` 与写账本指纹。
3. 点 **「使用发布页 Agent（不创建任务）」** → Agent ID 自动填 `demo-support-assistant`（只填标识，不固定版本、不转移权限）。
4. 在「消息」里输入问题，例如：`7天无理由退货有什么条件？`
5. 点 **「登记新 Run（尚未创建）」** → 进入两阶段写的 PREPARED。
6. 点 **「确认执行已登记创建一次」** → COMMITTED，拿到回执（证据 1）。
   - 只提交一次；不要重复点，也不要刷新等它自己收口。
7. 点 **「预览本人确认收口」** → **「确认收口此回执」** → 写锁解除（写账本回到「验签身份与账本读取完成」）。
8. Run ID 已自动填入 → 点 **「读取 Run 与待办卡片」** → 点 **「跟随／续读已持久化事件」**。

预期结果（实测）：

- 轨迹：`run.created → run.state_changed → context.assembled → rag.retrieved → model.request → model.response → run.done`，终态 `completed`。
- 「助手输出」是知识库原文摘录（示例 KB 的退货/退款条款），不是编造文本。
- 「模型用量」显示 `local-synthetic-extractive-v1`，Token/成本 0 —— **这是夹具的合成适配器，不是远端 Qwen**（见 §6）。

失败/卡住怎么读：

| 现象 | 含义 | 处理 |
|---|---|---|
| 「存在活动账本，已锁定所有写操作」 | 上一次写没有终结回执 | 点「只读核对写账本」→ 按提示「确认执行已登记创建一次」→「预览本人确认收口」→「确认收口此回执」。**不要新建**。 |
| `has no published version` / `Agent unavailable` | 版本未发布、或 0% 白名单不含本人 | 白名单主体必须是 `human:alice`（Runtime 的 principal 形式），不是 `alice` |
| `KB_VERSION_RETIRED` | Agent 冻结的 KB 索引版本已被新版本取代 | 重跑造数脚本（会自动建新 Agent 版本并指向当前 active 版本） |
| `RAG_INPUT_UNSUPPORTED` | 输入不止一条纯文本用户消息 | 消息框只填一段纯文本，别带附件/多轮结构 |

### 3.3 能力目录（工具 / Skill / 知识库 三个 Tab）

`/manage/capabilities`（默认「工具（MCP）」Tab）。

**工具（MCP）**

1. 「已注册连接器」→ **「读取连接器」**：应出现 `ticket-mcp`，`active`、健康 `up`、协议 `rest / ticket`、manifest 摘要前缀。
2. 「能力条目（工具）」→ 填 **发现主体** `human:alice`、**目标 Agent** `demo-support-assistant` → **「读取该 Agent 可见工具」**：出现 `ticket.get`、`ticket.search`（这是"该 Agent 的 core 绑定投影"，**不是全库清单**）。
3. 行内「详情」展开：`input_schema`、写规范、以及**绑定授权（section48）**——填 Agent ID 后可 `绑定/解除绑定/读取该Agent绑定`。绑定只影响发现面，不是执行授权。

**Skill**

点 Tab「Skill」→ **「读取 Skill 目录」**：应出现 `ticket-summarizer@1.0.0 · scanned · 通过 · 0 项 · 规则 2026.10-1 · 提交人 human:alice`。审批/吊销/上传在 `/manage/skills`。

**知识库**

点 Tab「知识库」→ **「读取知识库目录」**：应出现 `售后政策知识库（示例）· ready · 2 文档 · v1 · 挂载 Agent 2`，点「打开」跳知识库页。

### 3.4 知识库页（建设 + 召回 + 报告）

`/manage/knowledge`：

1. 「RAG用户访问令牌」已预填 → 点 **「应用知识库身份」** → 提示「知识库身份已核验」。
2. 「知识库（KB）列表」→ **「读取KB列表」**：`售后政策知识库（示例）`，2 文档、v1、挂载 2、状态「启用」，行内可「详情」。
3. 想从零建：展开「创建知识库（最小字段显式提交）」→ 建 KB → 上传 TXT（合成）→ 切分预览 → 建索引版本 → 召回测试。每一步都要显式确认，撤回/重建会提示影响。

### 3.5 Skill 审核页

`/manage/skills`：选 Alice → 点 **「查询」** → 表格出现 `ticket-summarizer@1.0.0 · scanned · 通过 · 0 项 · 规则 2026.10-1`。

- 「沙箱试跑」：填名称 `ticket-summarizer`、版本 `1.0.0`、样例输入 `T-1001 待处理` → 真实子进程执行（禁网、超时强杀），返回 `mode=code` 与 stdout。
- 「读取试跑审计」：看 append-only 审计。
- 「审批通过」要求**异人**令牌（禁止自批）；状态机是 `scanned → evaluated → approved → listed`，评测未跑时不会给你审批按钮。

### 3.6 能力工厂 · 调用测试台（真实通道）

`/manage/capabilities` → 「能力工厂 · 试跑」：

1. 「终端用户令牌」已预填（或手填）。
2. 填 **发现主体** `human:alice`、**目标 Agent** `demo-support-assistant`（试跑台与目录页同源，都是按 Agent 的发现投影）。
3. 点 **「读取该 Agent 可见能力」** → 在「选择能力」里选 `ticket.search`。
4. 参数 JSON 填 `{"q":"退款"}` → 点 **「发起试跑」**。

预期：返回 `ok: true`、`status_code: 200`、`duration_ms`、`audit_id`、`test_invocation: true`（服务端强制标记，前端关不掉）。

**如实说明**：示例 mock 工单的行级权限不属于 `alice`，所以 `ticket.get T-1001` / `ticket.search` 会返回 `404 ticket not found or no permission`；写工具 `ticket.close_batch` 需要 `dry_run_declared: true`（界面上勾选"影响预演"）。这不是故障，是权限与写规范真的在生效。

> 若看到 `HTTP 422：invalid catalog query`：说明写请求没带 `Content-Type: application/json`（fetch 传字符串 body 默认 `text/plain`），服务端按"缺 JSON body"判 422。该缺陷已在 `gateway-catalog.ts` / `capability-f3.ts` 修复；若你用旧构建仍复现，检查是否有缓存或未重启前端。

---

## 4. 重启 / 重置 / 清理

| 目的 | 做法 |
|---|---|
| 换端口重来 | 停掉 fixture（见下）再按 §1.4 重启；页面地址变成新的 `url` |
| 清空 runtime/console 数据 | 重启 fixture（数据在 `/var/folders/.../s12-workbench-*/`，重启即新库）；随后重跑 §1.5 |
| 保留数据重启 | 只重启前端：改前端源码会 HMR 自动生效；改 launcher/后端才需重启 fixture |
| 清空网关目录/能力 | `rm -f /tmp/kbq-page/gw/catalog.db` 后重启网关，再跑造数 |
| 全部停止 | `pkill -f start_r2_governed_replay_fixture`；`pkill -f verify_s12_workbench`；`pkill -f capability_gateway.main`；`pkill -f policy_service.main`；`pkill -f mcp_ticket.main` |

清理只停你自己启动的这些进程；不要动其他端口的服务。

---

## 5. 一次完整验收的最短路径（约 5 分钟）

1. §1 启动 4 个服务 + 造数。
2. 打开 `/manage/agents` → 选 Alice → 看到 5 个 Agent，其中 2 个示例为「已发布 0%」。
3. 点「复制新版本」→ 看到四步配置与实时预览（证明"怎么建的"可查）。
4. 点「试跑已发布版」→ 应用身份 → 填问题 → 登记 → 确认执行 → 收口 → 读 Run → 轨迹 8 条、终态 `completed`、助手输出为 KB 原文。
5. `/manage/capabilities` 三个 Tab 各点一次读取 → 工具有 2 条、Skill 有 1 条、知识库有 1 条。
6. `/manage/knowledge` 应用身份 + 读取 KB 列表 → 2 文档 / v1 / 挂载 2。
6.5 `/manage/capabilities` 工具 Tab 展开任一工具 → 绑定授权填 Agent → 「绑定」→ 提示「已绑定 …（core）」。
7. `/manage/skills` 查询 → 1 条 scanned；可选沙箱试跑。

---

## 6. 已知限制（不要在汇报里当成已完成）

1. **Agent Run 用的是夹具合成适配器**（`local-synthetic-extractive-v1`），回答是检索原文摘录，**不是** `.env.local` 的远端 Qwen3.8-27B。真实模型目前只接在显式验证（semantic / embedding / rerank）路径。把 Run 接到真实模型需要另立一批（Run 侧模型接线 + 预算与计费边界）。
2. 0% 预发布：必须显式指定版本、且主体在白名单内；未过正式评测不会放量。
3. 能力目录「工具」Tab 是**按 Agent 的发现投影**，不是全库清单；全库登记走下方 `upsert` 表单。
4. 演示身份不持久化：整页刷新要重选主体；窗口 29 分钟（可「重读隔离演示信息」续）。
5. 网关的 租户/系统字段：seed 里 `system` 为空，投影里显示 `—`；需要时在 upsert 时补。
6. `POLICY_ENGINE=baseline` 是基线策略，不等价于 Cedar 生产规则；要验真实规则请起 cedar-engine。
7. Skill 的评测回放与 Builder 第 3 步"可选 Skill 勾选保存"仍是既有 P1 出口（F3-SKL-03 判 PARTIAL），本指南不覆盖。

---

## 7. 排障速查

| 症状 | 原因 | 处置 |
|---|---|---|
| 能力目录/Skill 页 502 `gateway unreachable` | 夹具没拿到 `CONSOLE_GATEWAY_URL`，或网关没起 | 检查 §1.3 网关存活；重启 fixture 时确认该变量已设置 |
| 页面 401 `user token required` | 演示主体未选 / 令牌未预填 | 顶部选 Alice，再点该页的读取/应用按钮 |
| `/capabilities` 返回 422 `invalid catalog query` | 未带 `subject`+`agent` | 用页面上的「发现主体 / 目标 Agent」两个输入框 |
| 注册 MCP 403 | 网关与 fixture 的 admin token 不一致 | 两处用同一个值 |
| 调用测试台 403 `policy_unavailable` | 策略服务没起或引擎不可用 | 按 §1.2 起 `POLICY_ENGINE=baseline` |
| 页面写操作 422 `invalid catalog query` | 写请求缺 `Content-Type: application/json` | 确认前端为当前源码（本批已修 `gateway-catalog.ts` / `capability-f3.ts`）；纯 API 侧用 `-H 'Content-Type: application/json'` |
| 调用测试台 401 `missing bearer token` | 工单 MCP 未开 dev 身份头 | 按 §1.1 加 `MCP_TICKET_DEV_AUTH=true` |
| 造数 `409 published versions are immutable` | 版本已发布，脚本应建新版本 | 用当前 `scripts/seed_demo_capabilities.py`（已处理），别手改已发布版本 |
| 造数 `409 draft revision conflict` | 新版本行不存在却传了 `expected_revision>0` | 新版本必须 `expected_revision=0` |
| fixture 启动报 `formal mainline profile was not activated` | 少传 `--r2-*` profile 或环境被裁剪 | 用 `scripts/start_r2_governed_replay_fixture.mjs`，别手拼 uvicorn |
