# R2 Console 39项独立基线审查（H首阶段）

日期：2026-11-06。范围：八子agent计划H首阶段，只读盘点和G任务建议。本报告未修改应用、原型或总清单。

## 结论与证据边界

当前清单39项，16项有界实现、23项部分实现，维持全局状态结论。下表“现有事实”和证据为清单已有记录的逐项转录，不是本轮重新验收。H本轮完成了全局状态、实施计划、八任务计划、全部Console清单及AgentBuilder/AgentLifecycle源码审查；没有运行浏览器、没有生成新截图、没有重跑历史测试，因此不能宣称视觉一致或39项通过。其余页面的事实仍需后续定向审查与实际走查。

正式质量链涉及console.debug.05、console.release.01/05，必须等待B/C/D/E/F合并验证。知识/数据合成源、真实模型版本证明、正式IdP、成本、共享工件与生产调度等差异仍保留；不能由UI修复替代。

## G优先工作包（不触及质量链新模块）

| 优先级 | 源码发现 | 建议动作与验证 |
|---|---|---|
| P1 | AgentLifecycle.vue confirmAction（268–276）：写请求异常后pending保留，busy释放，确认按钮可以再次调用相同写请求；页面提示“先核对”没有强制约束。 | 写请求发出后无法确认成功时锁住重投，提供只读核对。请求成功但刷新失败应与写请求失败分开提示；原操作失败证据不能被后续刷新覆盖。测试：发布请求到服务端后断响应，连续点击不得产生第二次POST；核对不触发写操作。复用服务端claim/回执，不新建审批状态机。 |
| P1 | inspectStructure（67）不检查generation/当前selected，applyIdentity（151–170）没有清structuralCheck；旧请求可以在身份切换后写入新页面。 | 请求绑定身份代际与Agent/version；切换身份、切换版本和编辑草稿立即清检查。测试：延迟结构检查响应，切换身份后旧响应不得出现。 |
| P1 | saveDraft（202–213）写失败后无保存结果未知锁；快速保存可重复提交。当前页面本身没有未保存离开保护。 | 区分明确拒绝与无法确认，后者只能先读回核对；为编辑/复制/导入后的草稿增加dirty与离开保护，成功保存才清dirty。写锁逻辑与发布一致。 |
| P2 | AgentBuilder.vue reconcile（121）：发现同版本存在时只要求返回列表重新打开，保存一直锁住；没有可直接跳到已知草稿的核对入口。 | 提供显式“打开服务端草稿核对”入口，清楚区分“存在”与“内容一致”；不能以存在自动解锁覆盖。当前编辑仍应保留，离开需确认。 |
| P2 | AgentBuilder与AgentLifecycle已具备完整配置diff和配置预览，仍没有原型要求的草稿/发布双区并排及本轮视觉证据。 | 先补选定Agent的草稿/发布摘要对照、清楚标示生效状态；不展示臆造指标。对比复用differences，不改后端契约。390px溢出、键盘焦点与错误态需浏览器验证。 |

注意：AgentLifecycle新增正式质量报告接线归主agent/E/F协调，G不要并行修改共享质量接口。G如涉及同文件相邻代码，应先由主agent划分片段，避免覆盖。

## 逐项基线登记

每项证据路径是历史索引，本轮未重验内容。状态“有界”没有升级为全量通过。

| 编号 | 要求 | 基线状态 | 现有事实与保留差异 | 历史证据索引 | 主要源码入口 |
|---|---|---|---|---|---|
| console.agents.01 | Agent 列表：状态 / Owner / 部门 / Harness / 模型组筛选、排序、批量上下线 | 部分实现 | 列表筛选/排序/分页与显式版本批次发布、下线已接真实逐项执行/只读恢复/本人ACK；调用趋势、错误率、更新时间计量仍缺；批次非事务且UNKNOWN不重投。 | docs/status/r2-lifecycle.md；docs/status/r2-tenant-audit.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Agents.vue；AgentBuilder.vue |
| console.agents.02 | Agent 详情：人设与红线配置 | 已实现（有界范围） | 人设、提示词、禁止工具红线与config.presentation可编辑保存；模板输出要求为提示词约束，非强制Schema验证。 | docs/status/r2-debug-ui.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Agents.vue；AgentBuilder.vue |
| console.agents.03 | Agent 详情：能力挂载（Skill / MCP / 知识 / 数据集，核心预装 ≤20 计数提示） | 部分实现 | 已补独立知识/数据授权版本目录与显式保存、发布/运行重验和撤权；仅本机dev/SQLite合成源，不等于完整知识平台/生产连接器。 | docs/status/r2-next-model-version.md；docs/status/r2-next-resource-mounts.md；docs/status/r2-next-context.md；docs/evidence/r2-next-20261105/acceptance.json | apps/console-web/src/views/Agents.vue；AgentBuilder.vue |
| console.agents.04 | Agent 详情：模型配置与版本锁定 | 部分实现 | 新真实模型发布需显式不可变pin及原子请求协议；旧版只读盘点/漂移拒绝已落；完整模型版本配置/漂移管理UI和真实厂商证明仍缺。 | docs/status/r2-next-model-version.md；docs/status/r2-next-resource-mounts.md；docs/status/r2-next-context.md；docs/evidence/r2-next-20261105/acceptance.json | apps/console-web/src/views/Agents.vue；AgentBuilder.vue |
| console.agents.05 | Agent 详情：可见范围选择器（组织 / 角色 / 分组 / 白名单） | 部分实现 | groups/roles/allowlist实际配置与Runtime新Run访问判定、批次范围变更已接；完整组织树选择器/正式IdP组织同步仍缺，治理分组不自动授予Runtime权限。 | docs/status/r2-tenant-audit.md；docs/status/r2-lifecycle.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Agents.vue；AgentBuilder.vue |
| console.agents.06 | Agent 详情：高级（Harness 指定、上下文预算滑杆、并发与超时） | 部分实现 | Agent跨版本并发、七分区/总量预算、严格Schema配置和服务端约束已接；原型完整高级滑杆/双区视觉、MySQL真实竞争及物理provider并发未验。 | docs/status/r2-execution-acceptance-20261106.md；docs/evidence/r2-execution-20261106/acceptance.json；docs/evidence/r2-execution-20261106/browser-final-v2.log | apps/console-web/src/views/Agents.vue；AgentBuilder.vue |
| console.agents.07 | 草稿 / 发布双区差异提示与未保存态 | 部分实现 | 未保存提示/离开保护与真实版本配置diff已实现；原型草稿/发布双区并排布局尚需视觉验收。 | docs/status/r2-debug-ui.md；docs/status/r2-lifecycle.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Agents.vue；AgentBuilder.vue |
| console.builder.01 | 第一步 基础信息：名称、图标、所属部门、Owner | 已实现（有界范围） | 名称、图标标识、部门、业务Owner保存；实际admins变更已有独立治理/生命周期确认，业务Owner描述不自动授予管理权限；完整组织树仍缺。 | docs/status/r2-debug-ui.md；docs/status/r2-tenant-audit.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/AgentBuilder.vue |
| console.builder.02 | 第二步 人设：系统提示词模板、输出契约、红线策略 | 部分实现 | 人设模板、输出提示/红线保留；严格Schema服务端验证最终JSON且失败拦截已实现；有限安全子集，native内部循环不支持时拒绝，未自动注入格式提示。 | docs/status/r2-execution-acceptance-20261106.md；docs/evidence/r2-execution-20261106/acceptance.json；docs/evidence/r2-execution-20261106/browser-final-v2.log | apps/console-web/src/views/AgentBuilder.vue |
| console.builder.03 | 第三步 能力：从 Skill 商店与 MCP 平台挑选，实时显示上下文占用 | 部分实现 | 授权能力与资源固定引用保留；实际上下文分区预算可编辑并调用前拒绝，静态表单不冒充最终Token占用；完整实时原型占用布局待复核。 | docs/status/r2-execution-acceptance-20261106.md；docs/evidence/r2-execution-20261106/acceptance.json；docs/evidence/r2-execution-20261106/browser-final-v2.log | apps/console-web/src/views/AgentBuilder.vue |
| console.builder.04 | 第四步 发布范围：可见组织与角色、灰度策略 | 部分实现 | 组织/角色/白名单与灰度比例保存为意向，发布页显式应用实际访问范围与灰度；完整组织树、四步同屏正式发布仍未等价。 | docs/status/r2-debug-ui.md；docs/status/r2-tenant-audit.md；docs/status/r2-lifecycle.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/AgentBuilder.vue |
| console.builder.05 | 右侧实时预览与表单校验 | 已实现（有界范围） | 非法数字/Schema原文跨步骤保留并阻止保存；高级配置同步、扩展保留和服务端拒绝交互已验；配置预览不证明实际模型输出。 | docs/status/r2-execution-acceptance-20261106.md；docs/evidence/r2-execution-20261106/acceptance.json；docs/evidence/r2-execution-20261106/browser-final-v2.log | apps/console-web/src/views/AgentBuilder.vue |
| console.debug.01 | 流式输出区（text / thinking / tool_use / tool_result 分块） | 部分实现 | 严格模式整轮验证后才交付最终输出，不实时流出未验证文本；普通模式保留原流；隔离Echo草稿明确拒绝本批正式执行约束。 | docs/status/r2-execution-acceptance-20261106.md；docs/evidence/r2-execution-20261106/acceptance.json；docs/evidence/r2-execution-20261106/browser-final-v2.log | apps/console-web/src/views/DraftDebug.vue；Chat.vue；AgentDebugPreparation.vue |
| console.debug.02 | 工具调用轨迹时间轴，可展开入参出参 | 已实现（有界范围） | 正式Run与独立草稿持久工具事件及授权负载可展开；不披露原始thinking或越权数据；草稿仅本机echo工具。 | docs/status/r2-draft-execution.md；docs/status/r2-debug-ui.md；docs/status/r2-run-console.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/DraftDebug.vue；Chat.vue；AgentDebugPreparation.vue |
| console.debug.03 | 上下文区块占用可视化 | 部分实现 | 正式实际逻辑输入分区估算、当前请求限额、未知和预算拒绝展示；原生隐藏/媒体/provider精确计量及完整原型视觉未收口。 | docs/status/r2-execution-acceptance-20261106.md；docs/evidence/r2-execution-20261106/acceptance.json；docs/evidence/r2-execution-20261106/browser-final-v2.log | apps/console-web/src/views/DraftDebug.vue；Chat.vue；AgentDebugPreparation.vue |
| console.debug.04 | Token 与耗时统计条 | 部分实现 | 保留实际逻辑输入估算/耗时及真实Usage来源；预算超限不伪零，严格输出拒绝不抹去已报告Usage；成本/精确provider仍未知。 | docs/status/r2-execution-acceptance-20261106.md；docs/evidence/r2-execution-20261106/acceptance.json；docs/evidence/r2-execution-20261106/browser-final-v2.log | apps/console-web/src/views/DraftDebug.vue；Chat.vue；AgentDebugPreparation.vue |
| console.debug.05 | 一键固化为评测用例 | 部分实现 | 完成且本人ACK的Mock草稿可显式固化本人私有合成样例；正式Run一键脱敏固化共享评测集、审批/冻结/评分绑定仍未实现，不作为发布评测证据。 | docs/status/r2-draft-execution.md；docs/status/r2-debug-ui.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/DraftDebug.vue；Chat.vue；AgentDebugPreparation.vue |
| console.release.01 | 质量安全审核闸：机器检查项逐条过（规范 / 红线 / 试答回放） | 部分实现 | 模型/资源/上下文配置服务端检查与两端revision CAS已补；统一规范/红线/正式回放质量报告仍缺，开发flag不是正式质量证据。 | docs/status/r2-next-model-version.md；docs/status/r2-next-resource-mounts.md；docs/status/r2-next-context.md；docs/evidence/r2-next-20261105/acceptance.json | apps/console-web/src/views/AgentLifecycle.vue |
| console.release.02 | 版本快照列表与版本 diff 对比 | 已实现（有界范围） | 完整配置diff含模型pin/资源引用；Runtime与Console乐观revision阻止迟到覆盖；CAS冲突不代表远端回滚，须只读核对两端，不能盲重投。 | docs/status/r2-next-model-version.md；docs/status/r2-next-resource-mounts.md；docs/status/r2-next-context.md；docs/evidence/r2-next-20261105/acceptance.json | apps/console-web/src/views/AgentLifecycle.vue |
| console.release.03 | 灰度放量滑杆（哈希比例 + 白名单） | 已实现（有界范围） | 发布页已增加0–100灰度滑杆并保留数值/白名单；后端0%必须有明确白名单，实际下线使用独立offline而非0%空名单。 | docs/status/r2-lifecycle.md；docs/status/r2-tenant-audit.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/AgentLifecycle.vue |
| console.release.04 | 回滚确认弹窗与影响说明 | 已实现（有界范围） | 回滚影响说明、显式二次确认和服务端状态刷新保留；发布/灰度/回滚等写入口受持久Agent claim保护，未知先核对不重投。 | docs/status/r2-lifecycle.md；docs/status/r2-tenant-audit.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/AgentLifecycle.vue |
| console.release.05 | 发布前回归回放结果联动（未达标禁用发布） | 部分实现 | 不满足评测门槛服务端拒绝发布，前端只读重算/样例明细与显式确认仍复用；完整正式回归集/评分来源联动尚缺，flag通过不等于真实回归通过。 | docs/status/r2-lifecycle.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/AgentLifecycle.vue |
| console.runs.01 | Run 列表：状态 / Agent / 发起人 / 模式 / 耗时 / 成本 | 部分实现 | 真实筛选/分页、事件/计量；实际逻辑输入分区估算来源可查，可信费用及完整列表原型布局仍待。 | docs/status/r2-next-model-version.md；docs/status/r2-next-resource-mounts.md；docs/status/r2-next-context.md；docs/evidence/r2-next-20261105/acceptance.json | apps/console-web/src/views/Runs.vue；RecoveryDrill.vue |
| console.runs.02 | Run 详情：状态机图示与已走过路径 | 有界已实现 | 七种真实RunState与14条合法转移完整SVG及可访问文字图；真实inspector.state_path高亮已走状态/相邻边，事件不完整显式提示且不补猜路径。仅当前主体获完整历史授权后显式读取诊断；不替代模型原生checkpoint。 | docs/status/r2-run-console.md；docs/evidence/r2-run-topology-final-20261105；docs/evidence/r2-run-topology-final-20261105/r2-topology-browser-final.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Runs.vue；RecoveryDrill.vue |
| console.runs.03 | 事件日志表：seq / type / payload / 幂等键 / 时间戳 | 已实现（有界范围） | 真实授权事件表含seq/type/可展开payload/幂等或回执键/时间戳及增量读取；不完整诊断不推算全量统计。 | docs/status/r2-run-console.md；docs/evidence/r2-run-topology-final-20261105；docs/evidence/r2-run-topology-final-20261105/r2-topology-browser-final.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Runs.vue；RecoveryDrill.vue |
| console.runs.04 | Checkpoint 列表与「从此检查点恢复」 | 部分实现 | 事件重放检查点列表与发起人当前最后检查点显式恢复已接原resume；禁止回退旧序号/重执历史写，不是任意历史或模型原生会话checkpoint恢复。 | docs/status/r2-run-console.md；docs/evidence/r2-run-topology-final-20261105；docs/evidence/r2-run-topology-final-20261105/r2-topology-browser-final.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Runs.vue；RecoveryDrill.vue |
| console.runs.05 | 故障演练：杀节点后 60 秒内接续，写操作不重复 | 已实现（本机隔离演练） | 真实双Worker+独立Redis+临时SQLite演练SIGKILL后3.485秒接管，epoch1→2/seq1..15/工具调用及效果各1；已加显式Console触发/读取入口，页面集成由主agent验收；只证明工具结果已落账后的崩溃窗口。 | docs/status/r2-recovery-drill.md；/tmp/r2-recovery-drill-acceptance.json；/tmp/r2-recovery-drill-cancel.json；docs/evidence/r2-run-topology-final-20261105；docs/evidence/r2-run-topology-final-20261105/r2-topology-browser-final.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Runs.vue；RecoveryDrill.vue |
| console.runs.06 | 异步与定时 Run 创建及执行历史 | 部分实现 | 异步Run及本机mock/echo定时登记/历史/取消/观察/ACK已实现；默认显式执行，可有限JWT内存授权到期自动执行；重启需本人重新授权，非生产无人值守持久调度。 | docs/status/r2-run-console.md；docs/evidence/r2-run-topology-final-20261105；docs/evidence/r2-run-topology-final-20261105/r2-topology-browser-final.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Runs.vue；RecoveryDrill.vue |
| console.approval.01 | 待审批队列与超时倒计时 | 已实现（本机显式策略） | 同租户受限待批队列/分页与真实持久截止倒计时已接；仅dev显式配置等待时限，读取过期不自动变更Run；无正式生产等待SLA。 | docs/status/r2-approval-evidence.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Chat.vue（studioMode=approval）；services/runtime/src/runtime/api/approval_inbox.py |
| console.approval.02 | 影响预演卡：逐条列出受影响对象 | 部分实现 | 支持结构化dry-run工具的逐对象预演持久化并绑定call/参数指纹，最多20对象含计数/截断；不支持/失败/旧Run保持未知，不从入参猜影响，不保证任意真实工具预演。 | docs/status/r2-approval-evidence.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Chat.vue（studioMode=approval）；services/runtime/src/runtime/api/approval_inbox.py |
| console.approval.03 | 通过 / 驳回 / 超时三种结果与后续 Run 状态 | 已实现（本机显式策略） | 批准/驳回复用原执行；过期批准拒绝，显式expire可记录拒绝并收口Run，禁止静默重试；不配置后台自动超时任务。 | docs/status/r2-approval-evidence.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Chat.vue（studioMode=approval）；services/runtime/src/runtime/api/approval_inbox.py |
| console.approval.04 | 审批历史与审计留痕 | 已实现（有界范围） | 本人发起/处理历史与租户管理员最小投影分页、Run事件及审计回执已实现；历史权限/游标实时重验，不宣称全域无限历史或正式审计保留SLA。 | docs/status/r2-approval-evidence.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Chat.vue（studioMode=approval）；services/runtime/src/runtime/api/approval_inbox.py |
| console.audit-ops.01 | 操作审计列表与筛选 | 已实现（有界范围） | 时间/操作者/动作/对象筛选与同租户分页已实现；详情重新验当前管理归属，无跨域全量审计聚合。 | docs/status/r2-tenant-audit.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Audit.vue |
| console.audit-ops.02 | 操作详情与前后值对比 | 部分实现 | 授权详情与before/after并排已实现，新治理写记录摘要；旧审计无前后值时明确未记录，其他历史动作不能反推补全。 | docs/status/r2-tenant-audit.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Audit.vue |
| console.audit-ops.03 | 导出与保留期说明 | 已实现（有界范围） | 当前已授权页元信息CSV导出及公式转义、保留期说明已实现；非全量日志导出，未承诺固定留存天数或自动删除。 | docs/status/r2-tenant-audit.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/Audit.vue |
| console.tenant.01 | 租户信息与配额 | 部分实现 | 租户名称/说明与Agent数量配额持久化，同事务创建入口执行限额；未实现模型/Token/存储等全资源配额与生产计量。 | docs/status/r2-tenant-audit.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/TenantAdministration.vue |
| console.tenant.02 | 分组与成员管理 | 部分实现 | 当前租户治理组及已有目录成员选择/增删改已实现；不修改真实IdP组织/成员生命周期，治理组不等于签名令牌groups。 | docs/status/r2-tenant-audit.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/TenantAdministration.vue |
| console.tenant.03 | 角色绑定与 Agent Owner 分配 | 部分实现 | 实际Agent admins读取/替换与批次归属操作生效，Owner描述和ACL分离；正式IdP角色绑定仍未实现，不伪造角色授予成功。 | docs/status/r2-tenant-audit.md；docs/status/r2-lifecycle.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/TenantAdministration.vue |
| console.tenant.04 | 可见范围批量配置 | 已实现（有界范围） | 真实set_visibility批次冻结groups/roles/allowlist并逐项执行/重验/观察/ACK，Runtime新Run访问控制已接；非跨Agent原子事务，不将治理组自动映射IdP范围。 | docs/status/r2-lifecycle.md；docs/status/r2-tenant-audit.md；docs/evidence/r2-completion-20261105；docs/evidence/r2-completion-20261105/browser-final-15.log；docs/status/r2-completion-20261105.md | apps/console-web/src/views/TenantAdministration.vue |

## 集中验收建议

1. B/C/D/E/F：先用正式本机合成Run贯穿授权脱敏→数据集冻结→候选回归→质量报告→发布服务端重验；验证revision变更后旧报告失效，隔离fixture不能成为正式证据。
2. G：先验证未知写结果不重投、旧身份异步响应清理，再验证草稿dirty/取消/离开，以及桌面和390px双区布局。
3. 对39项逐项补证：正常、空、拒绝、失败、超时、未知按适用情况记录，不能将全仓通过数替代每项原型证据。H后续只读交叉审查B/C/F/G；主agent负责共享接线、完整浏览器链路与最终清单状态。
4. 浏览器端口、临时数据库、测试身份与令牌均由主agent统一分配。H首阶段未启动服务，未留下后台进程。

## 本轮读源摘要

- `apps/console-web/src/views/AgentBuilder.vue`：SHA256 `9034bb333e0173a3ec5203dcf9f491320c60c1c49121c776e4edbd2bbd0c7969`。
- `apps/console-web/src/views/AgentLifecycle.vue`：SHA256 `a8d4163cfb26fd0f38ea05cd5bc99a3450511f92e203f7a4a93be0d0c0dd4096`。
- `docs/design/acceptance-matrix.csv`：SHA256 `48ba6d6a3be74504adf2ffe7c62bda835f7725edb3da17dd40ee1d75c4425636`。
- `docs/status/project-state.json`：SHA256 `939dd151875052141361b849e527055c603509ba0130a037b6e1268b8f50b92c`。

行号对应本轮读源，后续作者修改后应按函数名重新定位。


## H独立审查第二阶段（B/C/F/G交付后）

本轮只读审查 `runtime/api/quality_capture.py`、`runtime/quality/datasets.py`、`runtime/api/quality_datasets.py`、`runtime/quality/common.py`、`runtime/quality/routes.py`、`QualityWorkbench.vue`、`quality-chain.ts`、`AgentBuilder.vue`、`AgentLifecycle.vue` 和 `lifecycle-receipt.ts`。未启动服务、未改作者代码、未自行重跑测试。主agent告知B20/C10/F6/G15单测及G3浏览器已通过；这些是作者/集成方结果，不冒称H独立测试结果，也不据此宣称真实全链通过。

### 需要F作者修复：当前选择与报告绑定失效（P1）

`QualityWorkbench.vue` 中的监听只覆盖agent/candidateVersion/candidateDigest/datasetId，没有覆盖regressionId。用户读取回归R1报告后把“回归ID”输入改成R2，R1报告和R1状态仍在，可能继续显示“当前报告满足本批质量闸门”。`loadReport()`只把响应ID与当前回归ID比较，没有要求当前展示的数据集、Agent、候选版本和配置指纹匹配报告绑定；报告区域也未展示完整绑定。

同时，改datasetId或agent只清report与回归同意，不清已加载dataset对象；`startRegression()`最终按dataset.value.dataset_id/agent_id执行，而不是当前输入值。用户加载数据集D1，再把数据集ID改成D2或Agent改成B，重新勾选执行同意后，仍可能启动D1/A的回归。服务端虽然仍会授权真实对象，但界面确认范围与实际执行范围不一致。

建议把“输入待加载值”和“已加载选择”清楚分离，或字段改变后立即清除当前dataset选择；启动前核对当前选择绑定。改regressionId即清regression/report；读回报告时绑定精确regression，并显示报告自身的Agent/version/config digest/dataset digest/evaluator等范围，当前输入与报告不一致不得暗示该候选已通过。身份切换已有代际与AbortController保护，不应用字段清理破坏成功accept后的状态。

必须新增的浏览器回归（现有F3未覆盖）：

1. 加载R1通过报告→改回归ID为R2→旧报告资格和旧状态立即消失，未发起POST；只读加载R2后只能展示R2绑定。
2. 加载冻结D1→改数据集ID为D2→启动按钮失效，重新勾同意也不能对D1发送请求；加载D2后才能启动D2。
3. 加载D1/A→编辑Agent为B→旧选择失效或明确保留为只读待加载输入，确认区域必须准确显示实际执行对象；不得以新输入名义启动A。
4. 候选版本/config digest变化后旧同意与报告失效；服务器返回另一Agent/版本/dataset绑定时不展示为当前候选资格。

发现已及时发送主agent，由F原作者修复；截至本次报告追加时未验证修复，不将F标记审查通过。

### G首阶段发现的修复核对

- confirmAction在发送前将操作转入unresolved并清pending；异常后后续写被锁住。只读核对调用GET，状态匹配后需用户显式结束，不自动重发。成功写与随后刷新失败现已分别提示。
- saveDraft同样在发出前记录unresolved；草稿dirty、复制/导入以及beforeunload/路由离开保护已补。
- inspectStructure现核对generation和selected；身份/版本/草稿变化清理structuralCheck，旧响应被忽略。
- AgentBuilder只读核对后给出服务端版本入口，保留当前编辑且不以“存在”解锁覆盖。
- lifecycle-receipt明确只比较当前意向状态，不伪称证明恰好执行一次；回滚/灰度/发布/保存/范围有对应比较。

这些源码修复覆盖H首阶段高优先级发现。本轮没有获得G双区完整原型视觉证据，不升级console.agents.07或39项总体状态。对HTTP明确拒绝G仍保守保持unresolved，可能需要另行改善可恢复交互，但没有放开未知重投。

### B/C审查边界与结果

本轮检查了：当前human/tenant/subject及Agent授权；capture仅本人已完成、连续完整事件、来源hash和快照绑定；有限公开文本策略及显式同意；预览不落账、确认按request_id与完整payload幂等并在冲突后读回；数据集仅本人/同Agent capture；草稿revision CAS、冻结不可编辑、冻结内容摘要；操作回执与审计同事务提交；读取重新验当前Agent权限；验证错误不回显私有请求内容、响应no-store。

在上述源码检查范围未发现与F问题同级的新阻断项，不等于证明所有竞态和真实权限环境均安全。B策略仅model-free/public/single-user-message，不含通用DLP；C仅私有数据集，不是共享成员管理。正式数据库竞争、撤权时序、实际完整链及生产环境仍由主agent后续证据区分。D/E报告与发布接线不在H本次审查范围，交A独立审查。


## H对F P1修复的只读复核

复核文件：`QualityWorkbench.vue`、`quality-chain.ts`、`tests/browser/r2-quality-chain-ui.test.mjs`及`tests/quality-chain.test.mjs`。未重复执行作者测试或启动服务；8项浏览器由主agent集中运行。

结论：此前P1所述的选择/旧报告绑定缺陷在本轮源码范围已闭合，集中浏览器结果仍待主agent记录。

- `watch(regressionId, ..., {flush:'sync'})`在手工变更ID时同步清空旧regression/report。
- `watch([agent,datasetId], ..., {flush:'sync'})`清已加载dataset及旧回归/报告/同意；候选版本或指纹改变同样立即清资格与执行同意。
- 成功接纳服务端数据集/回归时以`selectionUpdate`短暂保护同步赋值，避免自己触发监听清掉新选择；保护在finally释放，不跨异步请求。
- `loadDataset`核验返回dataset_id；`startRegression`再次检查dataset对象与当前datasetId/agent输入一致。`observe`核验响应regression_id。
- `assertQualityReportScope`要求回归ID、Agent、版本、配置指纹、冻结数据集ID/revision/digest全部吻合；`loadReport`在接纳报告前执行此断言。
- 报告现在展示自身绑定Agent/版本、数据集/修订、配置/数据集摘要、执行快照与评分规则，避免把资格隐含归给另一候选。

浏览器规格从3项扩到8项；新增5项覆盖改回归ID、改数据集ID、改Agent、候选版本/指纹变化及服务端错Agent/数据集绑定。新增单测覆盖scope各字段缺失/错配拒绝。测试为HTTP契约夹具，设计上覆盖这次前端状态缺陷；即使集中8项通过，也不能替代正式后端贯穿或真实权限/数据源验收。

本轮未发现上述修复引入同等级的新阻断项；不重复G审查，不变更39项基线状态。

复核摘要：
- `apps/console-web/src/components/QualityWorkbench.vue`：SHA256 `cf9065293092cdf928e6253750a5892f3fe1d16d50e88670da210c6e6c2bc574`。
- `apps/console-web/src/quality-chain.ts`：SHA256 `c120c113551eb6c898a6c8e88b1c7c184a78696f62671546a38a99572fc162de`。
- `apps/console-web/tests/browser/r2-quality-chain-ui.test.mjs`：SHA256 `7c4de686d3562aaad251a5dee98179d35108f1255cf4e987a0715809e73f0abf`。
