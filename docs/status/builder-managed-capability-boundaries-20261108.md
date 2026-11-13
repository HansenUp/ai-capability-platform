# 受管 Builder 能力边界与验收出口（2026-11-08）

当前增量实现了真实 Runtime 的受管五工具循环，尚不能称为“平台全部建 Agent 能力已可经自由自然语言自主使用”。本审计只采用已冻结源码、原需求与既有证据；不读取本轮独立案例/标签，不采用正在进行的模型运行结果。V9 维持 **NOT_QUALIFIED**；原 V7 NO_GO、V8 首轮编译失败以及旧分数不变。

## 原始需求和审计基线

[原需求](../design/conversational-agent-builder-plan-20261107.md)要求最终覆盖全部建 Agent 能力，同时复用 Runtime、Console、权限和人工发布链，不能给 Builder 管理员权限或绕过质量门禁。[原矩阵](../design/builder-capability-coverage-20261107.json)是 22 能力分类，记录原型 181 个稳定 ID；181 不是 181 项已实现功能。原型与矩阵 SHA 与旧 checkpoint10 一致，见[机器可读审计](builder-managed-capability-boundaries-20261108.json)。本批不修改原型、矩阵、旧失败或旧报告。

## 已实现的五工具及终止边界

| 模型工具 | 当前真实行为 | 不能推导的能力 |
|---|---|---|
| read_current_draft | 当前受委托目标的完整四字段基线；与初始绑定重验 | 不读取任意 Agent、不更换目标 |
| discover_tools | 当前 human/target 实际 Gateway 策略允许的有界目录 | 不授绑定、不调用任意业务工具 |
| discover_models | 当前已核验本地目标模型模板 | 不等于整个模型网关目录或新权重下载 |
| discover_rag | 当前授权、已索引合成 TXT 的唯一文档及最多两模式模板 | 不上传、不建索引、不自动回答或执行 NLI；来源验证可含神经计算 |
| propose_intent | 原生声明式意图经原编译器/授权兼容守卫变为完整候选及摘要 | 不保存 Agent、不确认、不发布；不是通用任意路径执行器 |

实现定位：[工具合同](../../services/runtime/src/runtime/execution/builder_managed_loop.py)、[V9 决策/观察编译](../../services/runtime/src/runtime/execution/builder_tool_decision_v9.py)、[实际 Harness](../../services/runtime/src/runtime/harness/builder_managed.py)、[私有 Run API](../../services/runtime/src/runtime/api/builder_managed_runs.py)、[Console 当前来源工具桥接](../../services/console-api/src/console_api/builder_managed_tools.py)。实际复用 Run/runner/ToolBroker 和持久事件；canonical Builder 定义受保护，内部版本为 draft、无质量通过标记、rollout=0，并非已发布或已准入模型。

初始 capabilities 为 null，只有真实工具观察进入编译上下文。schema/凭据/权限/来源变化硬停；仅已经成功解码的意图在纯编译阶段失败可成为固定 candidate_rejected 工具反馈，随后模型可以在新的真实回合修正。没有服务端修坏 JSON、补 persona 或静默删除冲突。finish 必须引用最后实际成功候选的 digest，后续拒绝会使旧候选失效。多源 RAG 歧义只反馈 selection_required，不虚构 profile。

循环硬限 8 步、6 次原生调用、累计 32768 token、默认 900 秒（配置仅 120–1800 秒）；它们是资源上限，不是正确性证明。V9 显式开启，旧 V1–V8/default 保留。私有 Run 非 durable；未知旧进程 Run 不重新 drive，不能宣称重启后自动恢复执行。

最终 Console Turn 事务才把候选变成普通待确认提案，复用 Session/Action/Agent revision CAS。用户查看完整快照/差异后人工确认，保存仍重验。模型没有 confirm/save/approve/publish/rollback 工具。每次原生调用前后重验当前来源；取消、撤权或基线变化不能被旧候选绕过。私有 inspect 只给安全事件投影；本地诊断显式开启、受容量/TTL限制，原文不送普通 UI。

## 22 项能力逐项出口

全部维持对原要求 **partial**。下表“已有”不代表本轮 V9 原生产品验证通过；缺少该能力专门实际证据时不借全套测试推断。

| ID | 当前可用用户路径/有界能力 | 未实现或未验证 | 下一真实出口 |
|---|---|---|---|
| AB-C01 | 会话指定目标；最终人工确认走共享版本/CAS | 模型不可自行创建版本、确认或选任意目标 | 验证新建及编辑目标的原生工具链，再覆盖版本复制 |
| AB-C02 | 四步表单/完整待确认配置中的 presentation | 无专用展示字段发现或受管编辑工具 | 按真实表单约束增加声明式编辑与独立验证 |
| AB-C03 | propose_intent 的 persona，候选四字段展示 | V9 原生准确映射尚待独立实际验收；旧 persona 失败保留 | 先验原生逐字 persona 与续聊保持 |
| AB-C04 | discover_models 观察已核验本地目标模板 | 仅有界本地模板；非完整模型网关/任意版本 | 验真实发现→选择→目标模型 Run，后补更多受管模板 |
| AB-C05 | 声明式 execution/harness 编译及最终兼容守卫 | 不是全部 Harness/执行模式；不能自动迁移不兼容配置 | 先验证可执行模板与冲突澄清 |
| AB-C06 | discover_tools 当前 human/target 的真实 Gateway 目录 | 只发现工具；受管 Builder 不提供任意业务工具调用或权限授予 | 原生发现→精确配置→人类保存→目标 Run |
| AB-C07 | 保存后 Skill 目录/精确配置/共享保存依赖守卫 | 五工具无 discover/apply Skill；旧真实证据仅配置未执行 | 先实现并验证真实 signed Skill 的目标执行再接模型工具 |
| AB-C08 | 完整配置与原共享校验路径 | 无专用红线编译/验证工具；JSON 可输入不等语义覆盖 | 冻结红线契约及保存/运行负例后接工具 |
| AB-C09 | discover_rag 当前授权合成 TXT 的冻结来源模板 | 不含一般知识/数据资产治理或上传索引工具 | 先验已存在文档选择，再明确其他资源种类边界 |
| AB-C10 | RAG keyword/neural_generation 已验证模板候选 | 模型循环不上传/建索引/生成答案/NLI评测；V9 NL 未验 | 真实 NL RAG 提案→保存→目标 Run→独立质量闭环 |
| AB-C11 | 人工表单/配置与既有发布范围机制 | 模型没有发布范围授予工具 | 保留人工发布并覆盖可见范围的真实授权校验 |
| AB-C12 | 既有当前 human/tenant/target 授权及撤权守卫 | 无 ACL 修改工具，Owner 展示不授管理权 | 保持授权外置，独立验撤权与跨身份拒绝 |
| AB-C13 | 消息/history/baseline 完整输入；受管调用有硬预算 | 未实现所有目标上下文/压缩/历史策略的模型配置覆盖 | 目标策略显式 schema 与预算验收 |
| AB-C14 | 原配置保留与共享守卫；循环自身预算受限 | 并发/分区/输出约束没有全套专用观察与语义编译 | 按平台真实配置协议逐项新增而非通用 JSON 冒覆盖 |
| AB-C15 | 人类保存后现隔离调试 UI/API | 受管五工具没有 debug/preflight；不自动执行目标 | 新增经明确同意的受管 debug 工具与真实 Run 绑定 |
| AB-C16 | 现目标 Run 输入/显式审批/取消入口；受管 Run 可实际取消 | 取消 Builder Run 不等于具备所有目标执行审批能力 | 先验当前受管取消/未知出口，再连接目标执行许可 |
| AB-C17 | 现 UI 明确 preview/consent/capture/freeze | 无 capture/dataset 工具；不自动把聊天/输出收为样本 | 保留明确采集同意并增受管候选/人工确认 |
| AB-C18 | 既有真实回归/报告/取消路径 | 五工具不创建回归、不编造质量报告 | 连真实新报告并校验 agent/version/dataset 绑定 |
| AB-C19 | 人工质量门禁/发布/10%灰度/0%回滚入口 | 无 publish/canary/rollback 模型工具，不能自动确认 | 报告绑定与人工发布优先，之后才考虑受管操作建议 |
| AB-C20 | 真实 Runtime Run/ToolBroker 持久事件及私有安全 inspect | 安全摘要不是原始工具内容；模型资格与业务效果仍分验 | 用实际原生 Run 验事件/usage/工具结果与交接 |
| AB-C21 | 深拷贝基线/未知扩展保持；旧 AB07 表单等价已实证 | 旧场景等价不能证明 V9 所有自由 NL 配置等价 | 以新原生输出逐类型比较完整四字段与人工路径 |
| AB-C22 | 受保护 canonical definition→Run/runner/Harness/ToolBroker→候选→原 Turn/Proposal；取消/恢复/CAS | 离线脚本真实引擎集成已验，V9 原生意图/完整产品闭环待验；非持久任务重启恢复 | 先完成独立原生资格及取消/撤权/未知集成出口 |

逐项源码、历史专门证据及范围在[JSON](builder-managed-capability-boundaries-20261108.json)。历史 V4 单场景自然语言模型选择/两次保存/目标 Run，只证明该场景；AB07 表单与对话四字段等价不证明本轮 V9。精确 `/set`、`/merge`、`/create` 是用户明确字段指令，人工 picker 是人工选择，均不能计作自由 NL 或模型自主能力。旧 signed Skill 实际证据只到目录→精确配置→依赖校验→人工保存，**没有 Skill 执行成功证据**。

## 本轮离线验收与模型资格分开

[固定候选最终报告](../evidence/builder-continuation-20261108/fixed-candidate1/final-candidate-acceptance.json)：1876 源文件，归档 SHA `7e6fd2006ceb07b30e225162c76dd9e34b4c40ca21619db33261471854ebc418`；2203 Python 测试、116 Node 测试通过；420 候选 Python 模块，0 source escape、0 drift、0 native 执行；双冷迁移、SDK/Console/Portal 构建和类型检查通过。[独立 SDK tsc 补证](../evidence/builder-continuation-20261108/fixed-candidate1/sdk-types-supplement/report.json)使用同一归档且无源码变化。归档不含模型权重。

[首次验证器失败](../evidence/builder-continuation-20261108/fixed-candidate1/candidate-reproduction.json)保留：2201 通过、2 失败。原因是 A 的 native 拦截器将 Popen 替换为函数，破坏依赖的 Popen[bytes] 类型用法；仅修验证器为兼容子类后，对同一归档和相同 2203 测试重新验收通过，没有删除测试、修改业务源码或降低阈值。上述离线结果验证软件集成与脚本驱动真实引擎，不证明原生模型意图正确、业务工具效果或完整产品闭环。

## 后续主线顺序

1. 先完成本冻结候选的独立原生 Run 验收：真实发现、编译反馈、正确四字段、必要可操作澄清，以及取消/撤权/未知恢复；保留所有失败，核实际 usage 与工具事件，不能只看最终文本。
2. 对通过的代表场景接人工确认→目标真实 Run→明确采集→新数据集/真实回归→匹配报告→人工灰度/回滚。模型资格和目标质量分开判断。
3. 按原矩阵逐项扩展受管工具：先正确的 Skill 目标执行和独立验证，再 debug/capture/quality；发布/ACL 保留人工门禁。每项以现服务真实权限、实际效果和独立负例为出口，不用通用 JSON 输入能力替代全平台能力。

本审计不新增功能、不运行模型、不为待验候选宣称 GO，也不将平台其他 R3–R9 原型模块纳入已完成范围。
