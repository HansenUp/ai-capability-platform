# R2交互及合成写安全质量重放统一验收（2026-11-06）

本批集中验收通过（PASS_LOCAL_R2_GOVERNED_REPLAY_MAINLINE）。八角色三槽完成两条新增质量发布闭环、独审、17项新旧真实UI与固定候选完整复现；本地有界通过，不代表完整R2完成。机器结果为本批acceptance.json。

## 主线与完成出口

主线未偏离：Agent配置 → 未发布真实隔离执行 → 显式固化冻结 → 新子Run实际回归 → 权限与质量重验 → 发布。此前交互和写工具只能调试治理，本批接入安全质量来源、真实新执行及发布。

- 必须显式配置quality_governed.policy=local-governed-replay-v1并启用本地环境开关；旧未启用配置保持原边界。原request_user_input默认internal不变；只有新显式公开合成质量配置使用单独public描述符与原样清洗的公开输入/回答，旧internal来源不能改标，需重新执行取证。
- 交互来源冻结实际问题、有限JSON Schema与本人真实回答（≤4096bytes、深度≤8、一次交互），绑定原调用/输入事件/源摘要与当前权限。新子Run必须真实产生匹配请求，再经既有provide_input和runner完成；不复制tool.result或伪造终态。
- 写来源仅ticket.close_batch/T-SYNTHETIC-*，验证真实请求、审批前决策、新异人批准、执行时参数摘要/有效期、allow决策、独立operation、executed/result与当前权限。每个新回归子Run重新等待新审批，由另一人员批准后，发起人读取精确末序号并显式continue。原审批仅来源证据，不授新执行资格；源Run/operation与子Run/operation必须不同。
- 受控continue持Run租约，按原子CAS将auth-required派发回执改为RESUMING；丢响应、并发、未知均不允许同次再派发。普通resume/input/工作台回答不能绕过回归入口。回执明确execution_kind、dispatch_state和continuation_available，页面刷新后也不得把working误当可重发。
- 新local-governed-interactive-and-synthetic-write-quality-v1质量scope执行全部用例必须可核验且通过，未知不能被全局比例稀释。报告展示实际新子Run验证得到的证据，pending不展示复制来源；服务管理摘要剥除逐条内容，不伪造用户JWT或推断旧角色。Runtime与Console均重验固定政策、摘要、计数及当前权限。
- 已完成执行按执行时的审批有效性验证，自然到期不等同历史执行违规；当前owner/approver撤权、policy deny、源/候选/参数变更或人工对账伪成功都不能发布。当前写子Run仅支持一轮新审批；过期时页面提供取消本回归并新建出口，不复用旧批准。

## 八角色三槽与唯一作者

A只读契约，B交互证据，C写证据，D实际新子Run执行与continue，E固化/冻结/来源重验/报告，F产品页面，G独立安全审查，H独立真实UI。父独占共享身份/消息/输入/runner接线、Console发布门禁、SDK/迁移/夹具及最终候选。无嵌套子agent，最多三活动子agent；作者交付不等于整链验收。

对应报告r2-governed-replay-a至h-20261106.md；D首次交付仅旧回归定向验证，后续两条真实HTTP链、G并发/未知验证及H/父页面集中验证其完整集成，不拼接局部数量宣称R2全量。

## 实际验收

证据目录：docs/evidence/r2-governed-replay-20261106/。

|范围|结果|证据|
|---|---|---|
|H新增真实UI|2/2通过，交互与写新审批两链均到100%发布|h-ui-verified.log、independent-h/|
|父新旧真实UI|17/17通过，新2与旧15；614.16秒|mainline-ui-final.log|
|父页面契约|26/26通过，HTTP mock与真实业务闭环分别计证|page-contract-final.log|
|Console服务|708通过/1既有warning|console-full.log|
|Console/Portal单元|722通过，Desktop未重跑|web-unit-final.log|
|API/OpenAPI/消息|117通过/1既有warning；含新增continue契约|api-contract.log|
|SDK/候选校验器|90通过；OpenAPI/SDK类型已更新|sdk-verifier.log、sdk-types.log|
|G独审|17通过/1既有warning|g-security-final.log|
|父真实质量与安全组合|19通过/1既有warning，范围含G，不能相加|parent-governed-security.log|
|固定候选|1493文件、86核心测试文件；1174通过/2环境跳过/6既有warning，冷迁移与SDK/双端类型构建通过|candidate-manifest.json、candidate-reproduction.json|

H与父的业务步骤均通过产品页面完成，无page.request/route/SQL代办；夹具仅初始化。撤权、并发、审批过期、未知派发等G后端验证不冒称已逐项真实UI执行。已完成Run即使残留RESUMING回执仍按完整真实事件评分；仍working且RESUMING只读恢复不可再派发。

## 原失败与修复

1. G实质发现：新子Run首事件主体被改写仍能读取。父补RunCreated主体、Agent/version/model与Run/parent/currentcandidate精确绑定，原失败原样通过；并补当前0%候选执行grant/retire、原输入/冻结数据集/反向child绑定与删除optin后的不回退检查。
2. F初版按不存在的binding.policy识别回归类型，且pending没有成功write_evidence，导致H真实写回归已等待新审批但页面无入口。现用顶层evaluation_scope和权威execution_kind；pending不伪造已执行证据。
3. 丢响应后的持久RESUMING不能仅靠Run working判断可继续。新增权威派发状态与布尔可继续字段，页面刷新先重新读取父回执；未知只核对/取消，后端CAS和租约仍独立强制。
4. H返回质量页后未重新读取数据集/候选，scope校验正确保留阻断。只补显式可见读取步骤后两条真实UI原样通过，没有降低门禁。两轮原JSON/截图/日志均保留。
5. 作者测试局部变量遮蔽、保留tools:[]预期等测试自身失败另存，不混称生产缺陷。追加测试曾出现无效UTF8/NUL尾部，原二进制和collection失败保留、恢复完整前缀后修复；最终固定690个Python源码严格UTF8/NUL/AST检查通过。

## 范围与保留缺口

本批仅dev/SQLite/签名合成身份、公开合成输入与本地broker operation/result效果；不接真实业务、付费推理、生产部署、正式通知，不提交推送。本批没有新模型下载，既有四本地模型及CPU引擎保留，权重不入源码归档。

当前仍是一次交互或固定单写工具/一轮新审批、精确参考文本与来源一致性。多轮/多工具组合、交互与写混合、任意provider/native、真实业务效果与下游幂等证明、通用语义/golden/DLP、多格式附件及生产组织/连接器/异节点工件恢复/调度留存等仍保留。Console39仍16有界/23部分，181编号保持，R2整体未完成。

H自有环境清理PASS见h-cleanup.json：首末6个已记录端口关闭，初次/最终专属SQLite及缓存移除，中间重启由更新后的launcher自清。父另起新环境做组合，不继承H数据；父环境3端口及令牌/私有SQLite/缓存均清理，service-cleanup.json为PASS；候选临时目录自动清理。合计9个已记录端口关闭，中间自清重启另有日志，不额外虚加端口数。

## 最终固定候选

固定1493文件，较上一批1465新增28/修改26/删除0；86核心测试文件共1174通过/2跳过/6warning，用时992.38秒。278个第一方模块全部来自候选，工作区来源逃逸0；源码0漂移。Runtime0022/Console0010冷迁移及init_db、SDK/Console/Portal类型和构建通过，无skip-build。690个候选Python源码严格UTF8/NUL/AST通过，181编号与原型SHA保持。

归档/private/tmp/r2-governed-replay-20261106-candidate.tar.gz；模型通过显式外部本地根目录逐文件锁定校验，不进入源码归档。本批候选首轮完整复现通过。仅PROJECT_STATUS.md、project-state.json与本集中报告为动态排除，19个历史Desktop诊断脚本继续排除。全部失败/诊断与历史证据保留，无提交推送。
