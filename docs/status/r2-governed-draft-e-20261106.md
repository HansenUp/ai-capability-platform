# E：独立本地生成质量链

交付新增 `runtime/quality/local_generation.py` 及既有capture、datasets、source_contracts、regression、report、reuse最小接线。复用现有Run与正式质量数据结构，不增加迁移，不改只读工具/TXT/RAG默认policy。父负责Console严格门禁与runner，F负责产品展示。

独立生成显式scope：`local-standalone-generation-reference-v1`。policy.local_generation固定本地model_digest、locked-local-chat-v1、exact-final-text-and-bound-fresh-inference、unknown:reject、semantic_claim:reference-consistency-only-not-factual-correctness，且require_all_local_generation_cases_passed:true。原全局数量/通过率阈值保持；独立生成任何case未验证/未通过均阻断。

预览与冻结case包含local_generation_evidence，schema=quality-local-standalone-generation-v1，execution_schema=local-standalone-generation-v1，锁定模型、完整ChatML prompt哈希、fresh_inference/offline、billing未知、answer哈希与实际input/output_tokens。只接单条public纯文本输入、单轮无工具生成；检查权威MODEL_REQUEST/MODEL_RESPONSE次序、真实模型Usage身份及2048/256上限，无RAG/tool/input/approval/hidden reasoning/taint/错误。生成模式缺少证据或模型、prompt或profile变更均拒绝。

显式确认固化→冻结→正式0%候选实际新子Run重推理→报告→发布沿既有入口。读取固化/冻结/回归前、报告与管理发布时重验原始Run全事件及RunInput摘要、capture绑定、当前owner授权和本地模型文件。管理请求不伪造JWT或旧角色，只接受当前明确owner grant或无约束ACL。回归子Run与source Run必须不同；每次实际新tokenize+inference，无源答案cache替代。

报告local_generation_evaluation.schema=local-standalone-generation-report-v1，含selected/verified/passed/policy_digest以及私有cases。管理summary删除cases，不泄露owner/source/child IDs及文本。报告只证明固定模型相对显式冻结reference的精确一致；不声称事实正确、语义质量或一般LLM准确率。B真实算术误答历史保留；本批正向质量样例有明确可人工判断的“春天”复述目标。

交互、人工审批与写工具来源不能复用旧只读或新独立生成scope；当前capture与regression对draft_lifecycle/draft_tools/user_input显式409。没有复制源审批记录到子Run，也不会通过回归静默再写一次。安全可重放的多步/写工具质量仍是保留缺口，不将执行治理通过误报为其发布质量闭环完成。

验证证据 `docs/evidence/r2-governed-draft-20261106/`：
- e-quality-regression.log：30通过/1既有告警，包含新增实际权重2项及旧纯文本质量、复用、只读工具/TXT实际链。
- e-quality-final.log：最终metadata加execution_schema后新增2项定向复验。
- e-mypy.log：5服务文件mypy通过；Ruff与git diff --check通过。

新增实际测试验证源生成→预览/确认/冻结→新实际推理回归→新scope报告→Runtime100%发布；source/child IDs不同，进程观察证明新tokenize+inference；管理摘要脱敏，篡改child fresh_inference后原报告失效。另验证模型digest/prompt_hash/fresh标志及混入交互/工具/RAG事件拒绝。产品页面全链、Console权威门禁及最终固定候选由父统一验收，不以API测试代替真实UI。

未提交推送，不接生产/真实业务/付费，不下载新模型，不将本批视为完整R2。
