# R2模型与受控交互草稿统一验收（2026-11-06）

本批集中验收通过（PASS_LOCAL_R2_GOVERNED_DRAFT_MAINLINE）。八角色三槽完成新增功能、独审、真实UI组合与固定候选完整复现；本地有界通过，不代表完整R2完成。机器证据为本批acceptance.json。

## 主线与新增行为

主线未偏离：创建/配置Agent → 真实调试证据 → 显式固化冻结 → 实际回归 → 质量达标发布 → 输入、审批、审计与回滚。本批将此前只能依赖RAG的本地生成扩展为独立生成草稿，并接通同一私有Run的人工输入/恢复/取消，以及合成高风险写审批。

- 独立生成使用现有固定Qwen2.5-0.5B GGUF/CPU引擎，显式local_generation策略，完整人设/历史ChatML提示、实际tokenize/inference，无回答缓存或隐式Mock回退；模型/完整提示摘要在model.request可核验。平台会话适配器仍为Mock，文本实际来自本地模型，两者在页面区分。
- 显式交互使用既有request_user_input/input/resume/cancel、原RunInput与事件重放、原私有快照和租约；每次挂起唤醒只允许持久化声明一次派发，丢响应不重建Run或重投未知结果。初次COMMITTED只表示命令回执，先ACK释放工作台锁，再管理原Run；GET回执按权威事件投影当前状态与答案。
- 写工具仅显式local-synthetic-write-v1与ticket.close_batch，真实broker、异人批准、参数摘要/有效期、原operation幂等和未知对账保留；仅T-SYNTHETIC-*公开合成参数。默认工具目录不改变，新夹具才公开该合成描述符。其效果仅本地broker operation/result，不是业务工单数据库变更，不是LLM自主工具规划。
- 独立生成新增local-standalone-generation-reference-v1质量scope：固定模型/完整提示/新推理证据、显式固化冻结、实际新子Run推理、来源重验、all-cases参考文本一致性、Runtime与Console双端发布核验。它不证明一般事实正确性；小模型算术误答原证据保留。
- 交互和写工具质量固化/自动重放仍明确拒绝，不能复制审批或继承旧只读工具/RAG资格；页面隐藏正式固化入口并说明边界。旧纯文本、RAG、只读工具与TXT质量链保留。

## 分工与隔离

A实际契约、B独立生成、C私有生命周期、D写工具治理、E来源质量、F产品交互、G独审、H真实UI；最多三活动子agent、无嵌套。父独占共享runner、草稿/消息/工作台API、Console质量闸门、夹具与候选集成。独立报告为同目录r2-governed-draft-a至h-20261106.md。

## 验收证据

证据目录：docs/evidence/r2-governed-draft-20261106/。

|范围|结果|证据|
|---|---|---|
|H独立真实UI|3/3通过，模型到发布、交互完成/取消、异人写批准/拒绝|h-mainline-final.log、independent-h/|
|父新旧真实UI组合|15/15通过，新3与旧12；597.51秒|mainline-ui-final.log|
|父页面契约|22/22通过（HTTP mock，不能算真实业务闭环）|page-contract-final.log|
|Console服务全量|684通过/1既有warning|console-full-initial.log|
|Console/Portal单元|714通过，Desktop未重跑|web-unit-final.log|
|API/OpenAPI/消息|116通过/1既有warning|api-contract.log|
|SDK/候选校验器|90通过|sdk-verifier.log|
|G独审及父API|G13通过；父含同Run输入恢复14通过|g-security-final.log、parent-private-security-final.log|
|固定候选81文件核心/迁移/构建|1096通过/2环境跳过/6既有warning；迁移与SDK/双端类型构建通过|candidate-reproduction.json|

真实UI业务步骤通过页面完成，无page.request/route/直接SQL代办；夹具仅初始化。G/C后端覆盖的超时、未知写、撤权、并发、篡改不虚算为H真实UI已逐项覆盖。页面契约与真实UI分别记证，交叠测试范围不相加为总用例数。

## 发现与修复

1. G发现输入处理内部按同名正式版本加载Hook/重试工具，虽API已验私有权限仍可能错快照。父将user_input底层统一为真实当前token→精确私有绑定；回答、重试/完成/跳过对账与凭据输入不回退正式版本，工作台路径亦传当前token。
2. G发现撤权者可经workbench prepare登记回答并占锁。父在pending_action登记/执行前统一重验私有权限（包括凭据、批准/拒绝），原失败原样通过。
3. F页面与H实际UI发现watch新数组导致读取同一Run后误清待输入提示；改为稳定身份key。撤权清内容后子组件卸载导致提示消失，改父级明确错误提示。原失败保留，7页面原样通过。
4. 新夹具的全局写参数守卫误拒旧初始化合成命名，已移除全局检查，实际新profile的broker当前身份/参数守卫保留。首次启动/失败日志保留。
5. H首轮恢复已ACK登记未填写可见原ID，按钮正确禁用；测试显式记录/填写后通过。父组合两处历史Mock页面断言仍匹配旧回执文案，仅同步测试文字，20通过/2失败原日志保留，最终22通过。
6. 首次固定候选为同步这两处历史页面断言主动中断，并非核心失败；原manifest/archive/log与中断说明保留，清理完成。最终使用重新固定候选完整复现，不拼接两次结果。

## 范围与清理

仅本地dev/SQLite、签名合成身份、已保留公开模型、无真实业务/付费/生产/正式通知/提交推送。模型权重留在.local/rag-models且不入源码归档，本批未下载新模型。

Console39仍16有界/23部分、181原型编号保持，R2整体未完成。尚缺交互/写工具的安全质量重放与发布资格、任意provider/native与真实业务工具、组合来源/多格式附件、通用事实/golden评测、生产组织/IdP/异节点工件与恢复、精确计费及生产调度留存。

H清理初次仍残留自有SQLite目录，父在确认3端口关闭后移除，原FAIL与修后PASS保留。父新组合夹具3端口均关闭，令牌/私有SQLite/缓存均移除，service-cleanup.json为PASS；候选临时目录已由校验器清理，temporary_resources_removed为true。

## 最终固定候选

源码1465文件，相比上一批1436文件新增29、修改29、删除0；固定候选核心1096通过/2跳过/6warning，267个第一方模块均来自候选、工作区源码逃逸0，源码哈希0漂移。Runtime0022/Console0010冷迁移与init_db、SDK/Console/Portal类型与构建通过，无skip-build。679个候选Python源码严格UTF8/NUL/AST检查通过；181原型编号及原型摘要保持。模型仅显式外部本地根目录供校验与推理，不进入源码归档。

归档 /private/tmp/r2-governed-draft-20261106-candidate.tar.gz；manifest及完整复现candidate-reproduction.json均在本批证据目录。动态文件仅PROJECT_STATUS.md、project-state.json与本集中报告，19个历史Desktop诊断脚本继续排除。此前各批证据不覆写，本批首轮中断和页面失败另行保留。
