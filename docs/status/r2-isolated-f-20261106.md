# F：真实隔离来源、工具与附件质量共享接线（2026-11-06）

本批共享质量服务已接通；最终产品真实UI、Console gate及固定候选由父统一验收，本报告不代替整批通过。

## 交付

- common.authorize_run_agent首先解析隔离DebugAttempt的不可变真实Run快照，避免同名formal覆盖来源；原Agent尚无Runtime版本时，仅本人已执行私有快照可支撑capture/dataset管理。回归仍必须显式授权已发布0%正式候选，不从草稿直接取得正式流量。
- 新增common.authorize_snapshot并按父转交修改B._current一行：来源已发布同名formal后仍能精确重读原私有快照，formal候选本身不降低snapshot检查。
- capture保留完整Run/单次输入/所有事件public与无taint的要求；显式quality_tools只读合成profile可验证真实broker五阶段，使用末轮final response。附件沿原ContinuationInput/扫描/登记与内容哈希验证；无真实登记的协议JSON拒绝。
- 显式固化metadata进入不可变冻结case；新source_contracts在freeze/回归/报告/兼容预检边界重验，新的回归确实再调用runner与工具或重放同一附件正文。工具+附件/RAG复合来源暂明确拒绝。
- 已验证composed附件input中的哈希不被当作手机号脱敏；若输出包含该精确input，仅保护该已验子串，新增文本仍须clean不变。不是通用DLP。
- 服务侧管理报告不构造或伪造用户Principal/JWT。B/C service接口只用权威owner/tenant、当前显式owner ACL或unrestricted以及当前policy/schema/登记/内容验证；角色/组依赖无法证明则拒绝。
- 原capture绑定与完整原Run事件source_digest会重算；原来源删除、重分类、taint或变化会阻断冻结基准继续使用。G检出的child模型响应非public/taint误放已修，所有child事件与capture一样失败关闭。

## 报告契约

新evaluation_scope为local-readonly-tool-and-synthetic-txt-quality-v1；policy新增source_contracts与require_all_source_cases_passed。tool rules来自B固定RULES，attachment rules见source_contracts.ATTACHMENT_RULES；source_evaluation为local-source-quality-report-v1，包含source_types/selected_count/verified_count/passed_count/policy_digest，用户报告另含逐例metadata，management_summary不含cases/原文。任何未知、未支持或失败例不能被低全局通过率门槛平均放量。

旧纯文本及RAG默认policy保持，旧evaluator标识quality-exact-text-v1不改；新增source policy仅工具显式opt-in或冻结case有附件metadata时生效。

## 验证

- 新真实后端整链/边界9项通过（f-real-chain-final.log）：实际工具重新执行、offload拒固化、管理summary重验/当前策略撤回阻断、真实TXT正文重放及原上传篡改阻断、全局通过率0仍不能放过final answer失败、null metadata拒绝，以及plain/tool两种未发布草稿先固化冻结再正式回归，发布后仍可重读原source。
- 旧质量77项通过；综合B/C来源、F真实链和旧质量155项通过（f-authoritative-integrated-final.log）；最后只读预检畸形保护后，来源/复用专项27项重验通过（f-source-final.log）。
- G原9项独立安全反例修后通过（f-independent-security-fixed.log）。后续G新增draft receipt/events撤权漏读属于父draft API范围，曾在组合中94通过/1失败，记录保留，父统一修复和最终验证，F不冒称该次全绿。
- 10个生产模块mypy与Ruff通过（f-mypy-final.log、f-ruff-final.log）。不声明全Runtime再次通过。

首次F组合collection遇C附件文件追加区坏字节，原作者保留bin并恢复后UTF8/NUL0/compile通过；不归因其他作者。首次真实tool 409由测试全局20token门槛导致artifact offload，按既定边界拒绝正确；正向用实际默认8000门槛，保留20的负向，未降低生产阈值。初始诊断日志保留并清除其中的合成JWT片段。无新后台服务/commit/push。

## 文件

quality/common.py、datasets.py、regression.py、report.py、reuse.py、新source_contracts.py；api/quality_capture.py、quality_regressions.py；父转交的tool_evidence._current一行；新增test_r2_isolated_quality_chain.py。未改其他作者的草稿执行、附件模块、前端或SDK。

全部F源文件停止修改，待父统一集成与候选验收。R2整体仍未完成。
