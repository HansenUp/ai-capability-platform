# R2本地缺口批：A分类基线（2026-11-06）

本报告只分解现存23项部分实现，不把新增控件、边界文案或证据重分类当实现。全局仍为16有界/23部分；本批未执行测试与截图审查，全部实现/视觉出口为NOT_VERIFIED。上批通过结果仅作基线。

读取依据：AGENTS.md、PROJECT_STATUS.md、docs/status/project-state.json、docs/design/implementation-plan.md、acceptance-matrix.csv及已解码Console/Run原型；源码定向核对model_versions.py、ExecutionConstraints/context-meter、Runtime runs、agent_preflight及Console审计写入口。原型中的预算滑杆、版本锁、双快照、发布检查可用真实契约实现；样例趋势、85%质量分和费用不可复制为真实数据。

本批优先落地9项，另有5项本地有界跟进、9项以外部依赖为主。每条原始完整剩余差异在配套JSON保留，本文为执行摘要。

| 编号 | 分类/角色 | 本地可交付与可测出口 | 仍保留的完整要求边界 |
|---|---|---|---|
| console.agents.01 | followup / D | 展示授权当前页状态分布、更新时间和统计窗口；趋势/错误率只在完整事件和分母存在时计算。 翻页/筛选清除旧统计；缺分母不显示0%；批量UNKNOWN禁重放。 | 全量趋势、错误率和更新时间口径仍须真实完整数据及服务端聚合。 |
| console.agents.03 | external_primary / — | 沿用固定资源版本与撤权读回，明确local-dev授权边界。 撤权/跨租户引用拒绝；不可将无目录结果当删除成功。 | 权威知识与数据连接器、生产权限域和完整知识产品属于后续域。 |
| console.agents.04 | implement_now / E | 新增主模型/辅助alias不可变pin编辑与锁定摘要；绑定config.model_versions现有严格契约。 alias与key相等；拒绝latest等可变版本、坏SHA、缺字段；原始非法值保留；不宣称保存即网关核验。 | 真实gateway manifest一致性、atomic-model-version-v1及真实厂商执行证明仍独立验证。 |
| console.agents.05 | external_primary / — | 保留显式组/角色/allowlist和Runtime实际权限边界说明。 治理组不能充当JWT group；未分配用户和跨租户写拒绝。 | 完整组织树、正式IdP生命周期与同步尚缺。 |
| console.agents.06 | implement_now / B | 现有七分区预算与并发数新增可访问数值/滑杆联动，保留服务端限制和非法输入。 键盘与边界值、空值删除、超限拒绝；非法原文不被滑杆默认值覆盖。 | 真实MySQL物理竞争、真实provider并发及全部原型高级交互尚须独立证据。 |
| console.agents.07 | followup / G | 沿用真实双版本快照，明确本地编辑与发布快照区别；检查切换/刷新后旧gate失效。 同版本/跨Agent错误读回拒绝；390双卡可读；无保存就不更改发布快照。 | 完整原型编辑器等价尚未证实。 |
| console.builder.02 | followup / G | 机器检查列出当前严格JSON Schema与结构化红线子集的有效/不支持状态。 不支持的关键字不得绿灯；拒绝不完整Schema；不注入伪造系统约束。 | 原生hidden循环与完整语义/红线能力不属于当前结构检查。 |
| console.builder.03 | implement_now / B | 预算滑杆复用唯一执行约束契约；明确配置上限与实际使用量是不同数据。 保存/回读一致；空预算不补0；非法数字/Schema阻止写；未知实际占用不造进度。 | 真实实时token占用、精确供应商计量和完整动态预览尚缺。 |
| console.builder.04 | external_primary / — | 展示治理意图保存与真正发布两个状态，保留授权与canary范围。 草稿保存不产生发布；权限失败清旧结果；未知写先读回。 | 正式组织树、完整四步正式发布等价尚缺。 |
| console.debug.01 | external_primary / — | 保留严格输出整轮验证后投递和普通流式边界。 严格失败仍保留真实Usage；Echo草稿不得冒充正式约束执行。 | 原型所有执行模式/原生流式严格验证尚未等价。 |
| console.debug.03 | implement_now / F | 按实际七分区展示逻辑输入tokens、来源、预算和未知状态；可用图条提升可读性。 unknown不补0；incomplete总量不可当完整；拒绝和无meter分别显示；撤权清数据。 | 隐藏上下文、媒体和provider真实精确计量尚缺。 |
| console.debug.04 | implement_now / F | 展示实际时间与已报告Usage，区分逻辑估算/供应商Usage/未知费用。 预算拒绝不假造0耗时/0费用；严格输出拒绝仍保留真实Usage；坏数值不进入统计。 | 真实币种/单价/hidden或媒体精确成本尚缺。 |
| console.debug.05 | external_primary / — | 保留显式预览脱敏确认及公共纯文本有界捕获提示。 私有/工具/附件/隐藏上下文拒绝；提交前重新鉴权；未知写不重放。 | 共享/DLP策略、真实模型与复杂多模态捕获尚缺。 |
| console.release.01 | implement_now / G | 将真实配置结构、预算、pin形状及可信回归证据逐项列为机器检查；未检查项明确阻断/未知。 绑定当前Agent/版本/digest/数据集/规则；切换/刷新清旧通过；missing或partial不能绿灯。 | 完整语义质量、规范/红线规则与生产Langfuse链尚缺；形状有效不是网关有效。 |
| console.release.05 | implement_now / G | 展示本地固定分母exact-text回归的证据入口、覆盖数及缺失原因。 错误Agent/版本/digest、取消/缺子Run/未知均拒绝；不得由列表缺项推断无效写。 | 共享成员、通用评分及真实业务数据验收尚缺。 |
| console.runs.01 | implement_now / D | 基于授权Run及权威事件显示可信状态/模式、可证耗时、已报告Usage和当前页窗口统计。 事件不足显示未知；页窗口不得命名全局；不能用created_at差值伪执行耗时；费用未知。 | 全列表原型布局、服务端全量聚合和可信精确费用尚缺。 |
| console.runs.04 | followup / D | 明确恢复是当前owner最后可用checkpoint，展示checkpoint来源和不可恢复原因。 旧seq不可任意回放；owner切换清旧checkpoint；UNKNOWN不重复resume。 | 任意历史点/原生状态恢复及写工具重放不支持。 |
| console.runs.06 | followup / D | 明确local schedule、授权有效期、重启后重新授权；历史仅显示实际返回状态。 过期/重启/撤权不执行；取消未知先查；禁止把有限内存JWT说成持久凭据。 | 生产持久调度与真正无人值守授权/恢复尚缺。 |
| console.approval.02 | external_primary / — | 保留逐对象dry-run结构、数量/截断/未知来源说明。 max20；legacy未知不猜args；失败不伪造真实工具影响。 | 任意真实工具模拟与真实业务效果证明尚缺。 |
| console.audit-ops.02 | implement_now / C | 为本批Agent实际新写事务内保存安全结构化before/after；服务端资源标识不可被payload覆盖。 写回滚无孤立成功审计；跨Agent/跨租户不可见；敏感prompt/token不入快照；旧记录明确未记录。 | 历史无快照不可补造；未覆盖动作仍无before/after，全产品历史回填不在本批。 |
| console.tenant.01 | external_primary / — | 保留真实Agent配额与读回；模型/token/storage额度显示未配置/不支持。 事务并发拒绝越限；不能将未知配额显示无限或0。 | 模型/token/storage配额和生产计量尚缺。 |
| console.tenant.02 | external_primary / — | 保留已知本租户目录与治理组CRUD，明确与认证目录分离。 跨租户、未知成员拒绝；身份改变丢弃旧读回；未知写不因列表缺项解锁。 | 正式IdP成员、组织生命周期与同步尚缺。 |
| console.tenant.03 | external_primary / — | 保留Agent管理员实际授权与业务Owner分离、批量结果逐项显示。 治理组不升级签名角色；自我锁出与跨租户/未授权写拒绝。 | 正式IdP角色及组织级角色生命周期尚缺。 |

## 集成及独审出口

B：滑杆必须与数字输入共用原配置字段，保留非法原文；键盘、空值、上限、disabled、保存回读均需覆盖。E：主/辅助alias编辑应复用现有不可变pin契约，不放宽发布/执行网关一致性；保存不代表真实模型证明。G：机器检查逐项标明local_structural_subset与not_checked，当前版本、digest或刷新变化必须清旧passed；不能用本地pin形状替代gateway有效性。A后续只读独审这三角色，不改作者文件。

C的安全摘要应覆盖实际写路径，区分创建/更新/删除和无变化；保留服务端_resource精确标识，审计写与业务写同事务，不记录密钥和原文prompt。D/F只采用当前权限下真实返回的事件/Usage；估计、缺失和未知不转换成0，统计窗口明确。所有未知写继续先读回，不能根据列表未出现就允许重放。

统一验收由主agent负责：正向、空、拒绝、非法、超时、UNKNOWN、撤权；1440与真实390宽度、键盘；定向后端与HTTP浏览器证据分离；候选冻结后全量/冷迁移/类型构建，不继承上批通过。实现交付后再更新配套JSON证据，本阶段没有产品或全局清单变更。

## A独立源码复核：B/E交付

本阶段只读检查B的ExecutionConstraints/BudgetEditor/budget-editor及E的model-version-config/ModelVersionConfig和主agent Builder接线，未运行服务或全仓测试。未发现新增阻断问题；此结论只覆盖源码路径，不等同本批完整功能或视觉验收。

B已实际增加总输入与七分区Token整数滑杆、数字联动；未配置不写默认值，非法/null值保留，错误存在时滑杆不绕过校验，容器非法时仅允许高级JSON显式修复。主agent已把高级JSON移至跨步骤共享，避免null预算导致第二步无法前往修复入口。与原型0..60百分比份额不同，实际Runtime是独立Token上限，本批保持真实契约，不伪造总和100%或实时占用。并发仍为既有数值契约。

E已实际增加主/辅助别名固定声明编辑、JSON与卡片、删除和冲突显式重载。字段、key/alias、最多16条、小写SHA和可变标签拒绝与Runtime形状一致。非法原文保留；未知字段不能被行编辑静默丢弃；Object.fromEntries保留__proto__自有key。Builder以v-show保留编辑状态，在第二步和save中的validate循环执行validity校验；disabled、savingAllowed和UNKNOWN锁仍保留。形状合法并不证明主模型已具备pin，最终发布/执行仍由Runtime检验主/辅助覆盖及新鲜gateway一致性。

作者报告B定向单元9、E单元6及各自类型通过；主agent报告B+旧执行+D浏览器组合8通过。A本阶段未重跑，E浏览器和最终集中结果待主agent回填；未检视截图前不标视觉通过。模型真实厂商证明、精确上下文占用、生产MySQL竞争、全部高级原型等价等完整缺口继续保留。G尚在实施，机器检查清单尚未独审。

## A补审：模型截图与G机器检查

已实际查看docs/evidence/r2-local-gaps-20261106/shots/model-pin-config-1440.png及model-pin-config-390.png：模型配置组件桌面双列、窄屏单列，主/辅助别名卡片、未网关核验提示、完整JSON入口和显式保存说明可见可读；焦点框未被裁掉。长SHA在输入框内只显示部分，需内部水平浏览或JSON核对完整值。两图是组件范围，不能据此确认完整Builder布局、非法/冲突态和键盘行为全部通过。主agent补报E浏览器4/4通过；最终集中日志仍由主agent回填。

G源码复核覆盖AgentLifecycle、ReleaseChecklist和release-checklist。真实增加配置结构读取与分层检查表；结构响应需匹配Agent/版本、digest形状、local_structural_subset/not_checked及issues一致性。机器清单把结构子集、pin形状、授权/执行重验、未接语义规则和正式回归来源分开，无全项绿灯或本地通过即发布逻辑。正式回归须当前引用一致、runtime-quality-v1且formal；开发flag不升级为真实评测。选中/刷新/身份代际/引用/草稿变化清除旧结果，异步结果以generation和当前记录身份接纳；原发布服务端裁决与UNKNOWN禁重放未放宽。未发现新增阻断问题；G三条浏览器待集中，未看G截图不声明G视觉通过。

本次只更新A两个文件；agents04/06、builder03、release01/05记SOURCE_REVIEWED_PENDING_FINAL_ACCEPTANCE，并保留原始完整差异。其他角色未独审部分继续NOT_VERIFIED。16有界/23部分不变；结构形状、配置滑杆及证据展示均不替代真实provider、精确成本、IdP或生产条件。


主agent集中结果回填：新私有DB最终29文件129/129浏览器通过，新批19项包含其中；Console641、单元684通过；最终计量/Run元数据/inspector26定向通过（其中H5真实绑定/HTTP）。Runtime全量1377/10环境跳过发生在最后selector修复之前，不能冒称该全量为修复后重跑；修复后范围由26专项及固定候选核心覆盖。结果仍仅有界增量，不升级16/23或R2整体状态。
