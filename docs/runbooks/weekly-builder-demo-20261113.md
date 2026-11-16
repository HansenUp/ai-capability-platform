# 本周交付演示 Runbook（2026-11-13 目标交付）

适用：本地合成环境。**版本与增量口径（QR08 校准，勿再引用"全程零生产代码改动"）**：
- **历史 HB 阶段**（HBO0–HB07 及 candidate12 收窄演示包）：当时的工作区生产源码与 candidate12 **逐字节一致**，该阶段的"零生产代码改动"仅对它自己成立；
- **后续 C批 / R-KB批 / F3批 / F4批 及本轮 KB 质量修复（QR01–QR08）均为真实生产代码增量**，不是零改动；
- **固定候选状态**：`candidate16`（archive `6dca5abb…`，2286 文件）覆盖到 **R-KB批**（其 manifest 含 `rag/kb.py`、`api/rag_kb_v1.py`、`0024_rag_kb_v1.py`，scope 自述 candidate15 **plus** KB 对象），**不含 F3/F4/计划§57 及本轮 KB 质量修复**（按评审结论，候选创建剥离为 8 项全绿后的独立交付动作，见 `docs/status/kb-quality-repair-tasks-20261113.json`）。
- **因此**：本 runbook 的"已验"结论必须按路线分别标注其对应候选/源码，不得把任一旧候选当成"当前全部代码"。

执行人：任何按步骤操作的用户；无需改数据库、无需脚本代办业务步骤。全部演示链在产品页面完成；夹具只做环境初始化。

## 0. 支持范围（先读）

已验演示链：M1表单链/对话链/真版本回滚、M2最小受管循环、M3本地单文档RAG（对话配置→表单读回方向）、M4关键阴性出口（双入口Schema漂移409/撤权403、草稿CAS陈旧revision 409）。质量链（固化→新回归→报告→人工灰度10→0）支持现场实走（本地CPU模型，较慢）或引用已验权威证据（见§11证据索引）。

本版新增三条路线（2026-11-12/13 验收，均为**页面走查 + 服务端 API 级证据，未做浏览器 PASS_PRODUCT 取证**）：

- **路线E 能力目录 → 建Agent → 运行见效**（C批，整体 PASS_WITH_PARTIAL）：MCP Server 注册与真实探活、能力条目登记、绑定授权、Builder 第3步从目录选取、准入 `admitted_tools_source=gateway_catalog`、五阶段 Run、撤权/下架阴性。由此 **selected 工具生命周期**（目录→绑定→选用→准入→发布闸门→Run→撤权/下架）从"不在范围"移入已验有界范围。
- **路线F RAG 知识库工厂全链**（R-KB批，12/12 PASS_API_LEVEL）：KB 一等对象、多文档摄取、切分预览、不可变索引版本 v1/v2、四模式召回工作台、EvalSet 冻结→既有质量回归、真版本回滚、D8 挂载契约、Run 回答带引用、撤权/漂移阴性。由此 **表单侧 typed RAG 配置（D8 契约）与知识库建设**从"不在范围"移入已验有界范围。
- **路线G 能力工厂 F3**（PASS_API_LEVEL 有界）：MCP Schema 同步与参数级 diff 评审、调用测试台（真实回环 HTTP、写级 dry_run 声明、不是 Run）、Skill 沙箱试跑（有 scripts 真实隔离执行、无 scripts 如实不可执行）。

### 0.1 Skill 链证据分档与成立条件（演示时必须照此表述，QR07/QR08）

| 环节 | 实际证据类型 | 不得宣称 |
|---|---|---|
| 录入 / 沙箱 / 双人审批（禁自批）/ listed / 吊销失败关闭 | 真实 HTTP + 真实状态机 + 真实签名（API 级，E2E `skill-fullchain/parent-e2e`） | — |
| **"评测回放"** | **仅回执一致性门**：`items[].passed` 由脚本硬编码全 pass、链上**零用例执行**；网关只核了"每用例一次 + 重算 pass_rate + 阈值" | 不得称"已做真实评测/模型回放" |
| **挂载** | Runtime `POST /admin/agents` **直写 `config.skills`** → 发布经网关 `/skills/resolve` 冻结 `skills_lock` | 不得称"Builder 第3步可选集勾选保存" |
| **"吊销即时"** | 依赖脚本注入 **`SKILL_REVOCATION_TTL_S=0`**（每检必拉吊销列表）；默认值 30s | 不得用 TTL=0 承诺默认即时撤权 |
| **合成 `run_ref` 被接受** | 依赖 **`GATEWAY_ENV=dev`**（生产会强制 `langfuse:` 前缀） | 不得称生产同语义 |
| 平台签名 | 仅由 Runtime 验签成功**间接**证明；**无 `manifest.sig`/`kid` 读回证据** | 不得称"已核对签名 kid/mfa"（`mfa` 无对应实现） |
| 运行期差异 | MockHarness + `load_skill` 渐进披露（`skills` 分区 51 vs 0 tokens、`tool.result.skill.sha256` 同源） | 不得称"真实 LLM 指令跟随差异" |
| 日志类证据 | `runtime.log` 0 字节、`gateway.log` 仅 1 行 | 不得引用日志作为证据 |

不在本演示范围（修订后）：通用自由NL/任意文本、全量390审计、跨租户/注入产品页级计证、远端RAG、真实业务/付费/生产。

**档位与未达项（按批次如实保留，勿在演示中口头补齐）**：
- **F3-SKL-03 = PARTIAL**（不是"未做"，也不是 PASS）：链路本体（录入→沙箱→评测门→异人审批→listed→lock→运行期差异→吊销失败关闭）已取证到 API 级，但 **(a) 评测回执为零执行的本地合成数据**、**(b) 挂载由 Runtime admin 直写 `config.skills`，未经 Builder 第3步可选集→人工勾选保存**。判定见 `docs/status/capability-factory-f3-skl03-final-verdict-20261113.md`。
- 仍未覆盖/未达：F3-MCP-04 准入侧 `SCHEMA_STALE` 产品级、页面 PASS_PRODUCT 取证、PDF/OCR 与多格式摄取（F4）、定时轮询与重索引进度 UI、neural 模型 KB 路径页面级（本机 503 未验）、selected 工具正式质量回归整链与页面三态卡显式选 selected（C-SEL-01 历史 PARTIAL 记录保留）。

## 1. 环境启动（约2分钟）

```bash
cd /Users/mahansen/Work/ai-platform/ai-capability-platform
R2_FIXTURE_LIFETIME_SECONDS=3600 node scripts/start_r2_governed_replay_fixture.mjs
```

- 输出 `R2_GOVERNED_REPLAY_READY http://127.0.0.1:<port> metadata=<ready.json路径>` 后，浏览器打开该URL（默认落到 `/manage/agents`，身份 default/ops/TENANT_ADMIN）。
- 该夹具=真实迁移+签名合成身份+formal主线profile（含RAG/generative/faithfulness/governed），本地回环；到期自动清理；Ctrl+C 提前停止。
- 页面导航：左侧域内导航（Agent列表/零代码搭建/调试台/发布与灰度/Run记录/审批中心/操作审计），另含 **能力目录 `/manage/capabilities`**、**知识库平台 `/manage/knowledge`**、**Skill 审核 `/manage/skills`**。顶部可切换演示身份（USER/ADMIN/TENANT_ADMIN/PLATFORM_ADMIN）。

### 1.1 用户令牌从哪来（合成身份说明）

路线E/F 涉及的手填令牌入口（都不是真实账号，来源是夹具启动时写出的合成身份文件）：

- 启动行打印的 `metadata=<ready.json>`：该 JSON 内有 `tokens` 字段，指向同一临时目录下的 `tokens.json`（权限 0600，含 `alice`/`bob`/`alice_fresh`/`foreign` 等键）。
- 演示统一用 `tokens.json` 里的 `alice` 值；服务端解析出的主体即 `human:alice`（KB owner、能力绑定授权主体、AgentBuilder 挂载校验都用它）。
- 对应页面入口：`/manage/capabilities` 顶部"网关动作用户令牌"与"RAG令牌（知识Tab）"、`/manage/knowledge` 顶部"RAG用户访问令牌"、`/manage/builder` 目录/挂载区的"当前用户令牌"、调用测试台的"终端用户令牌"。
- **身份必须对齐**：AgentBuilder 要求"当前管理用户必须与令牌对应的 `human:<user>` 一致"，所以填 `alice` 令牌时 Console 工作身份也要切到 user=`alice`，否则服务端直接拒绝（不匹配时页面提示回列表切换工作身份）。
- 令牌只存在于本机临时目录与页面内存；夹具退出即删。不要复制到文档、聊天记录或日志（本 runbook 不含任何令牌值）。

### 1.2 各路线前置与耗时

| 路线 | 额外前置 | 现场耗时 |
|---|---|---|
| A 表单链 | 无（默认 profile） | 约10分钟（质量段另加20–40分钟） |
| B 对话链 | 无 | 约10分钟 |
| C 最小受管 | 无 | 约10分钟 |
| D 本地单文档 RAG | 无（默认 profile 已含 `--r2-rag`） | 15–40分钟（本地CPU模型较慢） |
| E 能力目录 → 运行见效 | 见下（工具/目录 profile + 网关管理令牌 + 自备回环 MCP server） | **新增**，约15–20分钟 |
| F RAG 知识库工厂 | 默认 profile 已足够；页面填 `alice` 令牌 | **新增**，约30–45分钟（含评测回归） |
| G 能力工厂 F3 | 需**另起 F3 单 lane**（见§8），默认夹具不含其表 | **新增**，约20–30分钟 |
| H 发布/灰度/回滚 | 无 | 约10分钟 |
| 阴性出口速演 | 无 | 约5分钟 |

路线E 的启动命令（在§1基础上追加环境变量；`GATEWAY_ADMIN_TOKEN` 与 `CONSOLE_GATEWAY_ADMIN_TOKEN` 必须同值，仅进程内使用）：

```bash
cd /Users/mahansen/Work/ai-platform/ai-capability-platform
export GATEWAY_ADMIN_TOKEN=demo-admin-token CONSOLE_GATEWAY_ADMIN_TOKEN=demo-admin-token   # 必须同值
export SKILL_FS_DIR=/tmp/$(id -u)-cap-demo/skill-store   # 避免写宿主 ~/.ai-platform
export R2_DISABLE_CONSOLE_CLOSEOUT=1 RUNTIME_SELECTED_ADMISSION=1
export R2_BUILDER_CONVERSATION=1 R2_BUILDER_TOOLS_PROFILE=1
export R2_SECTION48_TOOLS_PROFILE=1 R2_SECTION48_AGENT_ID=section48-demo
R2_FIXTURE_LIFETIME_SECONDS=3600 node scripts/start_r2_governed_replay_fixture.mjs
```

（以上与 C批/R-KB 验收所用夹具参数同源；`RUNTIME_SELECTED_ADMISSION=1` 是"准入按目录 fresh 派生"的前置，缺它时准入会走白名单基线。）

另需一个**回环 MCP server**（新式 streamable-http：`initialize → notifications/initialized → tools/list → tools/call`，路径 `/mcp`）。可直接复用已归档的合成 stub：`docs/evidence/weekly-builder-delivery-20261113/capability-catalog/parent-e2e/raw/s1b-mcp-stub-server.py`（先复制到自己的临时目录再运行，别在证据目录内跑）。

## 2. 演示路线A：表单链（M1，10分钟）

1. `/manage/builder` → 四步搭建。**注意：部门为必填**（缺失会提示"请填写 Agent ID、版本、名称、部门与 Owner"）。
2. 第1步：名称/ID/部门/Owner → 第2步：选人设模板或填系统提示词、模型别名 default-chat → 第3/4步按需 → **保存草稿**（出现"草稿已保存"状态卡，右侧预览"已与页面基线同步"）。
3. 同对象读回：列表页"编辑草稿"或直接 `/manage/builder?agent=<id>&version=1`，字段完整加载，可见"已保存版本工具兼容核对"只读卡。
4. 调试：`/manage/draft-debug?agent=<id>&version=1` 发起真实草稿Run（本地模型，耗时视配置）。
5. 质量与发布段（可选现场走，约20-40分钟）：`/manage/releases?agent=<id>&version=1` → 固化评测用例→冻结→新回归→报告→人工灰度10%→撤回0%。**权威已验证据**：Q01（`public-form-q01-owner-01`，published/revision4/人工10→0）。

## 3. 演示路线B：对话链（M1，10分钟）

1. `/manage/builder-assistant` 用自然语言描述需求（如"帮我建一个客户服务助理，语气专业，输出结构化摘要"）。
2. 系统必要时澄清 → 按澄清卡片回答 → 生成提案 → **人工确认保存**（不替用户批准）。
3. 保存后在 `/manage/builder?agent=<id>&version=1` 打开同对象表单读回（双入口同revision等价）。
4. **权威已验证据**：MT02（`nl-mt02-owner-01`：必要澄清/create/update/keep、两次真实保存、target Run、报告、灰度；收尾含受控浏览器操作，如实说明）。
5. **驱动方式提醒**：本路线按人工页面操作演示（默认路径）。若需自动化driver无人干预重跑，MT02历史存在的response.text drain采集风险同样适用（WK16-B3 CHK-15）；现场演示一律用人工驱动路径，自动化重跑仅用于工程复现且须有人值守。

## 4. 演示路线C：最小受管Builder（M2，10分钟）

1. 对话入口建会话 → 工具模式选 **inherit**（继承基线）→ 提案 → 人工确认保存（C04 r2 同型流程）。
2. 三态切换演示：表单 **none**（显式tools[]）/ **selected**（精确引用）保存后，两入口读取同revision/full4一致；工具许可与文本配置支持分列显示（只读核对卡）。
3. **权威已验证据**：WK05/06（真实Runtime AgentVersion/Run/runner/ToolBroker发现提案+人工确认parent/action新child权威读回，public10+TXT-N01/N02）。

## 5. 演示路线D：本地单文档RAG（M3，按已验方向，15-40分钟）

**方向限定**：对话入口配置 → 人工确认保存 → 表单读回 → 真实Run/回归/报告/发布。

1. 上传TXT知识源（UTF-8≤64KiB）→ 对话入口选择RAG配置卡片（本地检索/重排/14B V4生成，已锁定）→ 人工确认保存。
2. `/manage/builder?agent=<id>&version=1` 读回同revision配置。
3. 调试Run提问（编号引用来源）→ 固化 → 新回归 → 报告 → 人工灰度（本地CPU模型较慢，RAG08全程约数十分钟）。
4. **权威已验证据**：RAG08（`local-rag08-owner-01`：target `run_2d72b090de654e4dbc2a`、child `run_6519ff4fc92546599827`、报告 `quality:68d78137-…`、published/rev4、unknown原request GET恢复）。

## 6. 演示路线E：能力目录 → 建Agent → 运行见效（C批，15-20分钟）

**档位如实**：本路线是 **页面走查 + 服务端 API 级证据**（C批判定 PASS_WITH_PARTIAL：C-CAP-01 正向 / C-CAP-05 目录选用 / C-CAP-06 自建工具五阶段 / C-CAP-09 撤权与下架均为 PASS_API_LEVEL），**未做浏览器 PASS_PRODUCT 取证**。执行后端是 governed-replay **合成执行器**，`tool.result` 自带 `simulation/external_effect:false`，**不是真实连接器 invoke**。请在演示中明确说明这一点。

1. `/manage/capabilities` → **工具（MCP）** Tab。先在该页"当前操作者（开发态身份头）"把 user 改成 `alice`、role 保持 `TENANT_ADMIN`、tenant `default`，并填"网关动作用户令牌"（`tokens.json` 的 `alice`）。令牌对应的主体是 `human:alice`，与后续 Builder 保存/发布要求的身份必须一致。管理动作另由服务端校验管理令牌与角色，非管理员时绑定/探活按钮为禁用态。
2. **MCP Server 注册**卡：连接器名称、Server URL（`http://127.0.0.1:<你启动的 stub 端口>`）、协议选 `MCP streamable-http`、认证 `继承调用方（OBO）`、所属系统、版本 → **登记并探活**。回执应显示 `已登记 … 激活状态 active · 健康 up · manifest <摘要>`；探活由**网关服务端**发起（stub 侧会真实收到两轮 `initialize → notifications/initialized → tools/list`）。不可达/不合规时保持 `inactive` 并显示 `last_error`，不会静默入库（fail-closed）。
3. **已注册连接器**表：点"立即探活"再核一次健康与 manifest；"版本与工具"展开可见逐工具 `只读/写` 与写规范校验错误。
4. **登记能力条目（upsert）**卡：能力ID（如 `notes.fetch`）、工具名、风险级别、数据分级、承载连接器 → **登记能力条目** → 进入"能力条目（工具）"表并显示 `published`。服务端校验承载连接器 manifest 与写规范，不合规或同租户重名 → 409（请求自报的治理字段不被采纳）。
5. **绑定授权**：能力条目行"详情"展开 → 绑定授权（section48）填 Agent ID、绑定类型 `core` → **绑定**；再点"读取该Agent绑定"核对。绑定只影响**发现面**（预载/可检索），不是执行授权——执行仍由策略服务在每次调用判定（页面有同款提示文案）。
6. **Builder 第3步从目录选取**：`/manage/builder` 四步搭建走到第3步，工作身份保持 user=`alice` 并填"当前用户令牌"（`tokens.json` 的 `alice`；用户与 `human:<user>` 不一致时服务端直接拒绝），从目录勾选上一步登记的工具（勾选即 selected 语义；三态卡上 selected 仍为只读回显），保存草稿。未绑定的工具在保存后的**发布闸门**处会被 403 `UNSUPPORTED_TOOL` 拒绝（闸门不因工具在白名单外而跳过）。
7. **运行见效**：对该版本做 0% 预发布过闸门 → 准入回执显示 `decision=admitted`、`admitted_tools_source=gateway_catalog`、`effective_tools=[…]`（目录 fresh 派生，非白名单回退）→ 调试 Run 事件序列应为 `run.created → tool.requested → tool.decision(allow, 经真实 PDP /authz/check) → tool.executing → tool.executed → tool.result(ok) → run.done`。
8. **撤权阴性（零副作用）**：回到 `/manage/capabilities` → 该能力详情 → **解除绑定（撤权）** → 准入 403 `UNSUPPORTED_TOOL`（fresh 重读目录）；新调试 Run 在 create-attempt **派发点即 403**，不产生 attempt/Run/RunEvent/模型派发。
9. **下架阴性（API 级，页面无下架按钮——如实标注差异）**：页面提供的是"解除绑定（撤权）"；目录下架需要对同 id 做 upsert `status=retired`，当前只在 API 级可用，演示时可口头说明或直接引用证据。下架后：目录读回 `[]`（published 过滤权威，binding 仍残留）→ 准入 403 → Run 派发点 403，且该 Agent 的 Run 集合不变（无新 Run）。审计可查 `mcp.server.register/probe`、`capability.upsert`（发布+下架）、`capability.binding.put`，actor 归因到操作者。
10. **恢复对照**：重新 PUT 绑定 → 准入 200 → 新 Run 五阶段复现。**权威已验证据**：`docs/evidence/weekly-builder-delivery-20261113/capability-catalog/parent-e2e/live.json`（含 `s1b-01..21`，五阶段 Run `run_513f421c8e8f42b085c0`）与同目录 `summary.md`、`api/`。

## 7. 演示路线F：RAG 知识库工厂全链（R-KB批，30-45分钟）

**档位如实**：12/12 条 PASS_API_LEVEL（判据 `docs/status/rag-factory-b3-final-verdict-20261112.json`），**页面走查 + 服务端 API 级证据，未做浏览器 PASS_PRODUCT 取证**。合成模式的向量是**特征哈希**、排序是 BM25/RRF 与规则重排，**不是预训练语义检索**；neural 模型 KB 路径本机 503，未做页面级验证。

1. `/manage/knowledge` → Tab **知识库（KB工厂）**。顶部"当前用户"填 `alice` 令牌 → **应用知识库身份**（回显 `default · human:alice`）。下方"接入与范围"卡说明本页检索试验不产生质量报告，质量回归走显式冻结 EvalSet。
2. **建 KB**：展开"创建知识库（最小字段显式提交）" → KB名称 + 切分策略（固定长度窗口 `char-fixed` / 段落感知 `paragraph`）+ 块大小（128–1024）+ 重叠（0–512）→ **创建KB**。列表字段（文档数/当前索引版本/挂载Agent数/状态）全部来自服务端权威聚合，未读取前不展示任何清单。
3. **四步摄取向导**（详情页 → "摄取向导 / 重索引（新版本）"）：
   1. **多文档上传**：`.txt`/`.md`，单文件 ≤64 KiB，UTF-8 无 NUL；每份文档回读 `sha256` 与解析状态（`parsed`）。失败出口真实且**无半写**：非 txt/md（如 `.pdf`）、超 64 KiB、重名。
   2. **切分配置 + 真实预览**：改策略/块大小/重叠后必须点预览（stateless 零写、`chunking_version` 派生串回显）；**预览项与最终索引 chunks 必须逐字一致**。未显式确认就建索引 → 422。
   3. **选 Embedding 模型**：从锁定目录选（维度 + 指纹入版本字段），不接受自由输入。
   4. **建不可变索引 v1**：版本字段（digest/快照/模型指纹）不可变；stale revision → 409 无半写。
4. **召回工作台**（详情页内，KB 有 active version 时出现）：检索问题 + 索引版本（默认当前生效）+ 检索模式（`关键词` / `向量` / `混合（BM25+RRF）` / `混合+重排`）+ top-k（1–8）/ 阈值（0–1）/ RRF k（1–1000）→ **检索**。命中卡显示 rank、服务端真实分数、文件名、块序号、字符区间、高亮 span 与各阶段分数；参数变化会清空旧结果；**无命中如实显示"无命中"，不伪造结果**。
5. **版本不可变与回滚**：改切分配置（如 256/32）→ 建 v2（新 digest）；v1 除 `status=retired` 外全字段不变；在"索引版本"下拉显式选 v1 仍按 v1 的 chunks/digest 复现（旧版本检索绑定保留）。Tab **版本历史与回滚** → "回滚到此版本" v1 → 权威状态迁移（v1 active / v2 retired，**digest 不重建**），默认检索收敛 v1；前滚是同一显式迁移动作。
6. **EvalSet → 既有质量回归**：召回结果每条点"**保存为测试用例（query+此期望块）**" → 填新评测集名称 + 绑定Agent → **创建评测集（draft）** → **冻结**（物化为既有 QualityDataset，回显 `evalset_digest` 与 `dataset_id`）。冻结后改用例 → 409；未冻结发起回归 → 409（绕冻结反例）。再填 Agent版本 + 候选配置摘要（64位hex，来自已保存候选 debug-readiness）+ 勾选 consent → **跑质量回归** → 跳既有报告视图（`children=[passed, not_passed]` 如实并列）。
7. **挂载 Agent（D8 契约）**：Builder 侧保存/发布走 KB 预检（`/v1/rag/kb/validate` 双门禁；挂载保存必须带终端用户令牌，否则服务端 401）。演示时核对 `GET /v1/rag/kb/match?agent_id&agent_version`：✅ 返回 `mountable=true` 带版本指纹（指纹 == 权威 digest）；❌ 四类原因全部服务端判定——`KB_RISK_EXCEEDED`（风险超）/`KB_BUDGET_EXCEEDED`（预算超）/`KB_INDEX_NOT_READY`（无索引）/`KB_UNAUTHORIZED`（未授权），授权修复后可转 ✅。契约成本按 chars-div-3 口径声明且随内容变化，前端/调用方自报的成本与风险**被忽略**。
8. **调试 Run 回答带引用**：挂载 KB 后发起真实 Run，`rag.retrieved` 为 KB 权威 recall 形状（`schema=local-synthetic-kb-search-v1` + `index_digest` 绑定），回答正文 = top-1 引用块原文（与工作台同源）+ span。
9. **门禁不可绕过与阴性**：无终端用户令牌直调 console 保存 → 401；发布无 token → 拒；产品保存/发布（0% 白名单）带 token 全链通过。撤权（KB 授权移除）→ Run failed 留痕 `KB_UNAUTHORIZED`；回滚后旧指纹 Run failed `KB_VERSION_RETIRED`（漂移显式拒绝，不静默降级）。
10. **夹具限制（如实说明）**：主夹具的 section48 `no-model` 屏障会把 `generation.complete` 无条件替换为 forbid，导致**旧** `/v1/rag/search` 抽取式链路 500——这是夹具设计性限制、非产品缺陷，同产品代码同 profile 的直连 fixture 复现 200。KB 工厂链（`/v1/rag/kb/*`）不受该屏障影响。**权威已验证据**：`docs/evidence/weekly-builder-delivery-20261113/rag-factory/parent-e2e/live.json`（S1–S12，KB `d9f3defc-…`、v1 `55f2c471…`、v2 `859269ea…`、Run `run_2b818da801434565b84e`）、`api/` 逐请求 JSON、`migration-0024-cold-upgrade.txt`。

## 8. 演示路线G：能力工厂 F3（20-30分钟）

**档位如实**：S1–S4 全 PASS_API_LEVEL（有界），**页面走查 + 服务端 API 级证据，未做浏览器 PASS_PRODUCT 取证**；真实 HTTP 仅到回环 server。

**前置（必须另起单 lane，默认演示夹具不含 F3 表）**：网关 `CATALOG_BACKEND=mysql` + SQLite，迁移 head 必须到 **0006**（`0004 cg_schema_sync` / `0005 cg_invoke_test` / `0006 cg_skill_sandbox`），外加回环 MCP server 与策略 stub（allow）+ `GATEWAY_ADMIN_TOKEN`。默认 `CATALOG_BACKEND=memory` 且未跑 0004–0006 时，页面会**如实显示"未接"/读取失败**，此时不要冒称已演示。

1. **MCP Schema 同步与评审**（`/manage/capabilities` 工具Tab 内"Schema 同步与评审（漂移防护）"卡）：填连接器名称 → **同步 Schema** → 网关真实拉取 server `tools/list`，产生**不可变快照** + 参数级 diff（新增工具 / 变更工具的参数 `old → new` / 删除工具；首次同步标注"无历史基线"）。快照历史同 id 不可重写，历史行内容逐字不变。
2. **评审二选一**：**确认并生效** → 匹配能力 `input_schema` 更新（如 `{q}` → `{q,limit}`）；**拒绝（保持旧版）** → 能力定义不变。已评审快照再评审 → 409 `schema_sync_stale`。没有 pending 快照时"快照历史"不会出现待评审按钮/漂移徽标（无 diff 即无可评审项）。
3. **漂移阴性**：在 server 侧改 manifest 但不评审 → 调 `/invoke` 得 409 `manifest_drift`（执行面按旧基线拒绝，不静默用新 Schema）。"立即探活"显示漂移 → "探活并激活此版本"（显式恢复动作）后执行面恢复。
4. **调用测试台**（同页"调用测试台（真实通道 · 不产生业务写）"卡）：填终端用户令牌（`tokens.json` 的 `alice`，网关据此走真实 PDP 判定）→ **读取已发布能力** → 选能力（`input_schema` 生成参数表单，不猜类型/不造默认值）+ 参数 JSON。写级能力必须勾选"**声明 dry_run**"（未声明则按钮不可用/服务端 409 `write_dry_run_required` 且**零业务调用**；声明后转发 `dry_run=true`）→ **发起试跑**。
5. 试跑回执：HTTP 状态码 + `duration_ms` + 审计 id + 原始结果/脱敏预览切换；页面明确标注"test invocation 标记：已附加（服务端强制）"。**测试台不是 Run**：不创建 Run / RunEvent / ToolOperation（可在 `/manage/runs` 核对无新增）。**读取试跑审计**表列 `ok/状态码/耗时/dry_run/错误码/操作者`，违规与成功两类都在。
6. **Skill 沙箱**（`/manage/skills` 页内"沙箱试跑（上传后、提交审核前）"）：填 Skill 名称/版本/入口脚本（可空：单脚本自动选，多脚本必填）/样例输入（stdin）→ **沙箱试跑**。包内有 `scripts/*.py` → **真实子进程隔离执行**（独立临时目录、最小 env、**禁网**、超时强杀），stdin→stdout 逐字；包内无可执行脚本 → 如实显示"不可执行（如实标注）"、`executable=false`、不伪造输出。回执含沙箱级别、禁网、`触碰 S9 状态: 否（分离）`——试跑不产生评测结论、不改版本状态（Skill 仍 `scanned`），只留 append-only 审计（含 operator 与输出摘要）。
7. **未覆盖（勿口头补齐）**：F3-SKL-03 Skill **真实全链**（上传→沙箱→eval 回放→异人审批→listed→挂载→运行行为差异→revoke，需 Runtime 与模型 lane）；F3-MCP-04 准入侧 `SCHEMA_STALE` 产品级可达性（仅 Runtime 单测覆盖）；页面 PASS_PRODUCT。**权威已验证据**：`docs/evidence/weekly-builder-delivery-20261113/capability-factory-f3/parent-e2e/live.json`（S1–S4 + `db.migration_head=0006` + `not_covered`）、`api/s01–s20`、`gateway.log`；判据 `docs/status/capability-factory-f3-criteria-b3-20261113.json`。

## 9. 演示路线H：发布/灰度/真版本回滚（M1，10分钟）

1. `/manage/releases`：对已发布Agent执行灰度调整、放量、**回滚到指定真版本**（同Agent多版本各自质量报告后真实rollback）。
2. `/manage/audit` 查看操作审计；`/manage/runs` 查看运行目录。
3. **权威已验证据**：RB01（`version-rb01-owner-01`：双版本各自报告+真实rollback+审计）。

## 10. 阴性出口速演（M4，5分钟）

1. **CAS 409（API 级已实测；双标签页 UI 流程未实测）**：已验的是 **API 探针**——对 `POST {console}/agents` 以陈旧 `expected_revision=99` 提交 → 409 `draft revision conflict; read the current draft before saving again`（服务端 CAS 真实拒绝，证据 `hb04-smoke/smoke-record.json` 的 `api_cas_probe`）。
   **未实测**：两个标签页同时打开同一草稿、A 保存后 B 再保存的 **UI 流程**。现场若演示该流程，属**待验步骤**，不得引用 HB04 冒充 UI 已测。
2. **Schema 漂移 409 / 撤权 403（只读兼容性查询；非保存拒绝）**：已验的是 **只读 GET** `/console/agents/{id}/versions/{v}/tool-compatibility?expected_catalog_digest=…` 与 Builder 会话同名端点——旧 digest → 409、撤权 → 403（证据 `section48-ui-c04-owner-01/case/live.json` 的 receipts；该场景 6 个 write 中不含这两次）。
   **未实测**：以"**保存**被拒"形式复现（`POST /console/agents` 因旧指纹/撤权返回 409/403）。如需该证据须新冻结场景并留当前原始回执。
3. **能力目录撤权/下架阴性**：见§6 第8–9步（准入 403 + Run 派发点 403 + Run 集合不变）。
4. **KB 撤权/回滚漂移阴性**：见§7 第9步（Run failed `KB_UNAUTHORIZED` / `KB_VERSION_RETIRED`）。
5. 未知/取消/超时出口：见§11索引中S48-05八切片异常矩阵。

## 11. 证据索引（权威对象）

| 链 | 对象/回执 | 证据路径 |
|---|---|---|
| Q01表单 | public-form-1794297259637@1，rev4，报告 quality:bf27c634-… | `docs/evidence/weekly-builder-20261110/public-form-q01-owner-01/` |
| MT02对话 | run_41a3e79b09564ca490da，报告 quality:7dba8502-… | `docs/evidence/weekly-builder-20261110/nl-mt02-owner-01/` |
| RB01回滚 | version-rb-1794300035844 双版本→回滚v1 | `docs/evidence/weekly-builder-20261110/version-rb01-owner-01/` |
| RAG08 | agent local-rag08-…，run_2d72b090…/run_6519ff4…，报告 quality:68d78137-… | `docs/evidence/weekly-builder-20261110/local-rag08-owner-01/` |
| C04双入口 | r1..r4/full4/两409两403/四计数0 | `docs/evidence/weekly-builder-20261110/section48-ui-c04-owner-01/` |
| M2受管 | public10 + TXT-N01/N02 | 同根 `native-public-10/`、`product-txt-n0{1,2}-*` |
| HB02缺口矩阵 | 45行/0阻断 | `docs/evidence/weekly-builder-20261110/handoff-hb02/` |
| HB04冒烟 | 保存+读回+CAS409实走 | `docs/evidence/weekly-builder-delivery-20261113/hb04-smoke/` |
| HB05冻结 | 候选12续冻声明 | `docs/evidence/weekly-builder-delivery-20261113/freeze/` |
| HB06复现 | 1402/2/9+254Node+冷迁移+构建 | `docs/evidence/weekly-builder-delivery-20261113/hb06-reproduction/` |
| 集中验收 | HB04–HB07滚动记录 | `docs/status/weekly-builder-delivery-acceptance-20261113.md` |
| **能力目录（C批，路线E）** | s1b-01..21；`admitted_tools_source=gateway_catalog`；五阶段 Run `run_513f421c8e8f42b085c0`、`run_636fe948c545491091e1` | `docs/evidence/weekly-builder-delivery-20261113/capability-catalog/parent-e2e/live.json`（+ `summary.md`、`api/`、`raw/`） |
| C批终局判定 | C-CAP-01…09 判定与反例覆盖（46条：25 live / 1 机制 / 20 本批未覆盖） | `docs/evidence/weekly-builder-delivery-20261113/capability-catalog/b3-final-verdict.json` |
| **RAG 知识库工厂（R-KB，路线F）** | KB `d9f3defc-…`；v1 `55f2c471…` / v2 `859269ea…`；EvalSet `8aed7ca2-…`；回归 `a1e5a247-…`；Run `run_2b818da801434565b84e`；S1–S12 全 PASS_API_LEVEL | `docs/evidence/weekly-builder-delivery-20261113/rag-factory/parent-e2e/live.json`（+ `api/s1..s12`、`migration-0024-cold-upgrade.txt`） |
| R-KB 终局判定（12/12） | 0 PARTIAL / 0 FAIL；D8 契约与四类 ❌ 服务端判定 | `docs/status/rag-factory-b3-final-verdict-20261112.json` |
| **能力工厂 F3（路线G）** | S1–S4；`db.migration_head=0006`；`cg_schema_sync/cg_invoke_test/cg_skill_sandbox` 计数 | `docs/evidence/weekly-builder-delivery-20261113/capability-factory-f3/parent-e2e/live.json`（+ `api/s01–s20`、`gateway.log`） |
| F3 判据与反例 | 10组×5条 + 43反例（FROZEN_UNISSUED） | `docs/status/capability-factory-f3-criteria-b3-20261113.json` |

## 12. 剩余任务清单（冻结时未关闭，见冻结声明）

必要完善6项（冻结时口径，历史保留）：WK-07旧pending真实v9整链、WK-12全组合异常矩阵、WK-13全量390等价审计、M3表单侧typed配置链（**C批/R-KB批后已由 D8 挂载契约 + Builder 预检覆盖，见§7第7–9步**；此处保留冻结时原始措辞）、MT02采集harness风险、Form旧缓存CAS UI分支。

能力工厂/知识库批新增未关闭项：F3-SKL-03 Skill 真实全链（eval 回放/异人审批/listed/挂载/运行行为差异/revoke）、F3-MCP-04 准入侧 `SCHEMA_STALE` 产品级、页面 PASS_PRODUCT 取证（C批/R-KB/F3 三批均未做）、能力目录页面无"下架（retire）"控件（仅 API 级可达）、PDF/OCR 与多格式摄取、A/B 对比与重索引队列（F4）、neural 模型 KB 路径页面级（本机 503）、selected 正式质量回归整链与三态卡显式选 selected（C-SEL-01 历史 PARTIAL 保留）。

后续外依赖：完整R3–R9、远端RAG、真实业务/生产。

## 13. 边界提醒

- 仅本地合成；不接真实业务/付费模型/生产/正式通知；不提交推送。
- 密钥/令牌只在进程内使用；不打印、不入文档（本文件不含任何令牌值）。
- 质量结论只覆盖已验有界范围（参考一致性/typed NLI/来源摘录），不冒称通用事实正确性。
- **路线E**：执行后端是 governed-replay **合成执行器**（`tool.result` 带 `simulation/external_effect:false`），不是真实连接器 invoke；文档/结果为合成基线。
- **路线F**：合成模式向量是**特征哈希**、排序是 BM25/RRF+规则重排，不是预训练语义检索；neural KB 路径本机 503 未页面级验证；主夹具 section48 `no-model` 屏障会误伤**旧** search 链路（夹具设计性限制，非产品缺陷）。
- **路线G**：真实 HTTP 仅到**回环** MCP server；F3 需独立单 lane（网关迁移 head 0006 + `CATALOG_BACKEND=mysql`），默认演示夹具下页面会如实显示"未接"，不可冒称已演示；Skill 沙箱试跑不等于 Skill 审核链。
- 三批新路线均为 **页面走查 + 服务端 API 级证据（PASS_API_LEVEL）**，**未做浏览器 PASS_PRODUCT 取证**；对外表述请保持该档位，不要升级为"产品级已验"。
- 演示超时兜底：重跑§1命令即得全新环境；已验链证据不受影响。
