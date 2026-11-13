# E：显式事实评测配置与来源交接（2026-11-06）

主线未偏离：本角色仅补生成式RAG的固定事实/引用/语义评测配置入口及来源说明，不扩知识平台范围。拥有知识页、Builder、rag-knowledge/rag-agent-flow、RagSources及专属测试；父维护quality-chain/faithfulness-evidence，D维护质量评分产品展示。

知识页在本地生成模式下新增“知识事实评测策略”，默认legacy（旧数字事实与引用），用户显式选faithfulness后必须“读取本地事实评测模型”。目录验证NLI模型固定身份/revision/digest、CPU/完整512pair不截断/固定单pair推理及政策阈值；投影剔除传入本地路径及工件清单。缺模型/坏政策不能检索或交接，不回退旧规则。检索请求显式generation.evaluation={model_digest,policy_version:'cited-claims-nli-v1'}，响应必须同绑定。检索条件签名包含评测选择/模型摘要；身份变化清空目录和旧来源，晚到目录不能恢复旧身份状态。

跨页hint使用rag_evaluation_digest与rag_evaluation_policy，必须同时存在并依赖生成模型和预训练混合/神经重排。Builder默认兼容模式，hint只选择意向，不直接保存；“核验知识库传入版本”按当前human/tenant重新读取文档、生成模型和评测模型。用户显式应用时再次核对当前模型和policy_digest后才写表单，保存及运行继续服务端重验。手选入口label“Agent RAG事实评测策略”，可显式读取本地事实评测模型。非法/空/unknown政策不能静默忽略。

正式Run来源新增“本次固定事实评测配置”区域，仅显示该Run绑定模型和政策，明确尚未执行或通过事实评分；实际评分在质量链核验，不把生成完成当事实通过。旧无evaluation的v4及v1-v3保持兼容。

验证：新增3个专属helper与旧检索/生成helper共34/34通过（e-helper-final.log）；Console vue-tsc通过（e-types-final.log），git diff --check通过。新增2个routed页面契约（r2-rag-faithfulness-config.test.mjs）syntax通过，覆盖不可用不回退与身份变化后晚到目录；实际浏览器由父集中执行，当前不冒称通过。没有调用真实模型推理或代办UI业务。

供F：知识region“本地事实评测模型”、status“本地事实评测模型可用”、summary“查看事实评测模型与政策”（JSON含public catalog与policy）；Builder可经hint一次重新核验并固定，Run region“本次固定事实评测配置”。
