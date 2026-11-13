# R1 C1–C4 核心契约与实现边界

日期：2026-11-05。状态：供主 agent 集成评审；不是已经实现的 API 清单。对应原型 `console.agents` / `console.builder` / `console.debug` / `console.release` / `console.approval`。仅审查本地源码与原型，不访问真实业务、模型或身份服务，不提交推送。

本文把**已有端点**和**建议新增端点**分开。对新增语义尚未实现测试的内容，不标记已验收。

## 1. 已有能力与不能复用成另一语义的边界

| 源码 | 已有接口 / 行为 | 边界 |
|---|---|---|
| `services/capability-gateway/src/capability_gateway/main.py` | `POST /capabilities/search`：binding/scope过滤、当前用户租户、策略批量判定；deny剔除，require_approval保留 | 是有界搜索，不是完整目录分页；依赖服务令牌和终端用户令牌 |
| 同上 | `GET /capabilities?subject=&agent=&names=`：core绑定与names相交 | 没有逐项policy判定；不能标成“已授权完整能力目录” |
| 同上 | `GET /capabilities/{cid}`、`POST /authz/check`、绑定管理端点 | 详情的租户可见性不等于实际执行许可；绑定管理不能授予用户基础权限 |
| `services/console-api/src/console_api/main.py` | `GET /skills`、草稿/评测/发布/灰度/回滚、`GET/PUT /agents/{id}/admins`、`PUT /agents/{id}/visibility` | Skill代理已有，但缺有效用户令牌仍不能伪造授权；admins是实际管理归属，presentation.owner不是ACL |
| `services/runtime/src/runtime/api/runs.py` | `GET /v1/runs`，普通用户仅本人；平台管理员可看本租户 | 不应为审批收件箱放宽原任务列表 |
| `services/runtime/src/runtime/api/messages.py` | `run_reader`、审批最小事件视图、approve/reject、既有Run固定版本续跑 | `allow_unpublished=True`用于续跑，不是通用草稿创建许可 |
| `services/runtime/src/runtime/api/workbench_create.py` | 冻结版本/配置HMAC、输入绑定、PREPARED→执行→回执 | 通用create仍选择已发布版本；不能静默发布一个草稿再声称草稿隔离调试 |
| `services/runtime/src/runtime/loop/toolbroker.py` | dry-run预演、参数指纹、审批后继续同Run | 预演目前在瞬时CardEvent中；不保证刷新后能从事件恢复 |

## 2. C1：最小授权能力目录与元信息

### 2.1 可优先实现的代理契约

建议新增 Console 只读代理（接口名需与目录实现 agent 最终统一）：

`POST /agents/{agent_id}/capabilities/search`

```json
{"version":"draft-1","query":"工单","limit":10}
```

浏览器携带 Console 管理身份以及**当前终端用户令牌**（沿用 `Authorization` 或 `X-AI-User-Token` 输入契约）；Console 验证 ADMIN角色、目标Agent租户/归属和版本。通过 `gateway_client.request` 获取服务令牌并转发用户令牌，不把服务凭据暴露给浏览器。请求Gateway已有 `/capabilities/search` 时，`agent_id` / `agent_version` / `agent_tenant` / `scope` 必须从服务端读出的版本快照组装，不能由浏览器扩展。

建议响应保留：`items[]` 的能力ID、name、description、input_schema、risk_level、data_class、system、tenant、decision、supports_dry_run、requires_idempotency_key，以及 `degraded`。必须声明 `snapshot_guaranteed:false`、`complete_catalog:false`；不能用20条上限证明全目录完整。

本批目录实现已选择可复用的权威身份绑定：用同一直接用户Bearer只读调用Runtime现有 `GET /v1/workbench/identity`，核验 `tenant_id == op.tenant`、`subject == "human:" + op.user`，再转发Gateway。该端点内部调用 `user_scope`，仅接受已验签直接用户，拒绝client_credentials和delegated；不能在代理中重新放宽。必须直接转发用户Bearer，不能调用会换成Console服务令牌的 `runtime_client.call`。OIDC sub可能是UUID，不把username猜测成sub；UI需显式使用已验证主体对应标识。身份读取失败时拒绝目录读取，不沿用旧scope或仅解码claims。

身份约束：Console开发身份头不证明终端用户身份，不能自行解码未验签JWT后宣称已验租户。Gateway正式鉴权负责验证服务/用户JWT，策略负责Agent/用户/能力租户约束。若Console需要返回“已验证的用户/租户scope”，应复用既有权威验签能力或增加Gateway签名身份投影，不能从普通SearchOut的空结果推断用户租户一致。最小代理只返回经Gateway策略过滤且与目标租户一致的能力；发现任一异租户项应拒绝整批，不静默吞掉并宣称完成。

失败：缺用户令牌401；无管理角色/归属403；目标Agent/版本不存在404（跨租户不泄露）；参数非法422；Gateway或策略不可用保持失败/未知，不改为成功空目录。Gateway策略明确deny的搜索项可被过滤，但“来源不可用”与“无可选项”不能混为一谈。

Skill沿用真实已上架接口；没有统一知识/数据集挂载端点时明确不可用，保留既有未知引用，不用checkbox模拟挂载。保存草稿不等于授权；发布/运行仍重新验证状态、版本、权限和撤权。

### 2.2 Owner与元信息

- `config.presentation.{name,icon,department,owner}`：业务展示信息，当前可保存在草稿配置中；不改变管理权限。
- `GET /agents/{agent_id}/admins` / `PUT .../admins`：真正归属。写操作要求TENANT_ADMIN、当前租户Agent存在，body为 `{"users":["alice"]}`，服务端去重并审计；不能把仅有业务Owner文字自动写成ACL。
- 将“Owner变更”设计为业务负责人变更还是管理归属变更，必须在界面与契约中明确两者；不要创建隐含权限提升。

## 3. C2：草稿隔离试跑与证据

### 3.1 本批安全最小实现建议

可以先实现**只读草稿调试准备/校验**，明确返回 `execution_supported:false`，包括：目标Agent/版本、draft状态、源快照摘要、模型/Harness/工具/Skill校验结果、是否存在可信计量、剩余原因。建议端点 `GET /agents/{agent_id}/versions/{version}/debug-readiness`（新增，不是现有）。ADMIN角色/归属/租户与读草稿一致；无写入、无发布、无模型/工具调用，不返回服务密钥或用户令牌。浏览器展示“配置可读取/校验通过”与“已运行”必须区分。

### 3.2 真正试跑前需要补齐的契约

建议后续以默认关闭、隔离本机mock profile起步，而不是放宽通用 `/v1/runs` / `_load_agent`：

1. Console只把经归属校验的精确草稿快照交给隔离调试执行通道；源AgentID/版本与目标试跑快照摘要冻结，不修改正式版本、rollout或可见性。
2. 调试Run有独立可识别的执行来源与快照绑定，复用现有用户scope写锁、输入绑定、PREPARED/执行/回执；未知执行结果保持锁，重载只读恢复，不重新创建。
3. 试跑只能使用显式登记的mock Harness与工具替身；不能接受任意Harness、真实模型别名/URL或真实副作用工具。试跑权限不是实际业务授权。
4. 保存期间草稿变化后：已准备请求执行前409；不能按当前草稿悄然执行。历史调试结果按当时快照显示，不能当新草稿的评测证据。
5. 不以“复制为另一个已发布Agent”或0%白名单预发布冒充未发布草稿调试。0%预发布是已有独立路径，可如实继续提供。
6. Token增量流、持久事件跟随和最终文本是三种不同能力；沿用事件跟随时不能称Token streaming。原始thinking不默认外泄。缺失Token、耗时、费用和上下文数据保持未知。
7. 固化评测用例须明确输入/输出的保留、脱敏、归属和版本绑定，显式提交；不能把用户Run自动写入共享评测集。

当前普通Run持久化只存Agent版本引用，runner会按版本读取配置；真正草稿可变试跑若不增加不可变调试快照存储及读取规则，就无法证明执行快照隔离。因此本批若无该完整实现，应交付准备/校验，保留“直接执行未实现”差异，而不是降低门槛。

## 4. C3：审批人收件箱、影响预演与超时

### 4.1 收件箱最小只读契约

建议新增 `GET /v1/approvals?limit=20&cursor=...&agent_id=...`，不改变 `/v1/runs` 语义。响应：

```json
{"items":[{"run_id":"run_x","agent_id":"a","agent_version":"1","state":"auth-required","pending_call_ids":["call_x"],"view":"approval","pending_deadline":null,"preview_status":"unavailable"}],"next_cursor":null,"snapshot_guaranteed":false}
```

只列当前用户有资格处理的、同租户、auth-required且仍有待批调用的Run。正式鉴权下只能human user，排除发起人，复用 `approver_denial` 而不是新增未经设计的角色白名单。当前判定不要求额外“approver角色”，不能在文档虚称已存在。发起人的本人任务仍走原任务页。

沿用 `run_reader` 的特殊隔离限制：`f4-data-query`、`synthetic-sales`、`synthetic-analytics` 等仅本人可读的profile不进入他人收件箱，平台管理员也不能越过该限制。列表仅最小元信息，不含聊天内容、工具参数、reasoning、附件或完整日志。打开详情后再次执行 `run_reader`，通过既有 `/v1/runs/{id}/events` 取得审批最小视图；状态切换或权限变化不可继续展示过期卡。

分页按稳定 `(created_at,run_id)`游标，限20/最大上限明确；分页读为实时非快照，前端去重。过滤必须发生在分页出口之前，不能先取20行再过滤却返回“没有下一页”。游标格式非法422；无用户令牌401、应用令牌403，跨租户目标404。不得返回全租户总数作为侧信道。

### 4.2 写入与预演

审批写入继续走已有 `/v1/workbench/attempts` 的登记、`.../{id}/execute`、本人ack，保持call_id/params_hash和请求序号绑定；不是新建第二套审批状态机。已有 `/approve` / `/reject` 亦不得绕过活动写锁。

现有 `_approval_view` 只开放run.created、run.state_changed、tool.requested、tool.decision；tool.requested去掉reasoning/hooks。当前dry-run结果在toolbroker `_approval_card`瞬时输出，刷新后不能保证可恢复。若要完整预演：服务端持久化经最小披露的预演结果及状态、预演时间、参数/资源摘要、来源版本；把安全字段纳入审批最小视图；前端只展示，不重算数量，不自动重跑dry-run。预演不支持/失败应为unavailable，不能显示0影响。

### 4.3 两种时间必须分开

已有 `ApprovalBody.ttl_seconds` 默认900，表示**批准后**的授权有效期，`tool.approved.expires_at`在批准时生成。它不是待审批的截止时间，不能据此显示待办倒计时或自动让Run超时失败。

待审批截止/超时动作当前没有等价业务契约。未定义时返回`pending_deadline:null`并显示“未提供”；需另外明确超时后重批、失败、取消等状态策略后才能增加自动状态迁移。不要新增计时器替代服务端权威状态。

## 5. C4：发布单、批量操作与生命周期

已有草稿POST、评测GET、publish POST、canary PUT、rollback POST及审计可复用；现有发布不是“提交发布单”。正式上架/下线的批量审批单、运行中Run处理、跨服务原子提交尚无等价接口。

本批可安全提供批量**只读预检**：显式所选的 `(agent_id,version)` 列表、每项管理归属与状态、当前评测闸门结果、每项待处理原因；不发布、不中断Run、不过写锁。逐项返回，不假装事务批量发布成功。

如果真正增加批量变更，应先定义：最大条数、重复项、每项冻结快照/评测引用、幂等键/回执、部分成功、未知结果、取消与恢复、可重试边界、操作者/租户/归属，以及发布质量闸门不能绕过。跨Console/Runtime非原子状态须显示未知并核对，不补写成功。不能机械循环N个现有publish请求后当成已完成发布单契约。

下线时是禁止新Run还是终止在途Run、是否保留指定用户访问、何时撤销旧版本与回滚，是需要明确的业务决策；在本批决定前只做预检，不能以“设置0%+空白名单”绕过现有预发布规则。批量Owner操作参照C1，不等同批量ACL变更。

## 6. 建议本批集成结论

| 可自主实现并测试 | 明确保留 / 需后续契约结论 |
|---|---|
| Gateway已有搜索的受限代理、真实上架Skill读取和错误态 | 完整统一目录、独立知识/数据挂载、上下文占用 |
| 草稿只读调试准备与校验 | 不可变快照隔离执行、Token流、用户Run固化共享评测 |
| 复用现有审批资格的最小收件箱、详情再授权 | 持久化逐对象预演、待批截止和自动超时策略 |
| 现有单项生命周期复用与批量只读预检 | 真正发布单/批量写事务、下线在途处理和权限型Owner语义 |

上述边界不是要求重新确认本机正常开发，而是避免为补原型页面擅自改写业务状态或安全语义。所有未完成条目保留在原型差异中，不能把本契约建议当作执行通过证据。

## 7. 验收清单

机器可读验收案例见同目录 `r1-acceptance-cases.json`。至少覆盖：权限/租户/归属、策略来源失败、撤权、stale snapshot、零写入证明、审批最小披露、分页过滤、重载恢复、call_id/params_hash、未知写锁与时间语义。契约测试须使用临时库、签名测试令牌和HTTP/mock工具替身；本报告未运行全仓测试或真实外连。
