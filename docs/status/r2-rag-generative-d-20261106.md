# D 知识页本地生成式问答配置（2026-11-06）

交付范围：唯一作者修改 `apps/console-web/src/rag-knowledge.ts`、`apps/console-web/src/views/RagKnowledge.vue`，新增生成helper专项与两项routed页面契约。不改Builder、Agent来源、共享质量页面或服务端。

知识页新增显式“知识回答方式”：原摘录模式保留，选择本地生成会固定本地预训练Embedding、hybrid和神经重排。用户必须显式“读取本地生成模型”核验当前签名身份下模型可用性，才能生成或交接；不可用时不降级、不隐藏换回摘录。模型名称、revision、清单摘要与固定推理参数可见。新generation引用只允许已锁定manifest_digest，挂载提示使用rag_generation_digest，仍须Builder按当前身份重新核验并保存。

检索结果parser支持v4真实生成元数据，检查所选模型摘要、提示版本/摘要、答案摘要、实际token计数、完成状态和有序引用集合；知识回答文本实际编号必须等于生成证据中的引用编号，来源列表显式标[1]等编号。无命中只接受no_match/零token/空引用。UI展示生成状态、模型、token、引用和完整证据；不将编号合法或来源完整称作语义正确性。

沿用身份generation/AbortController与未知写锁；检索签名另绑定回答模式及生成模型摘要。切换模式/模型/查询清旧结果和挂载交接，身份变化清模型可用性与旧来源。原神经索引未知回执只读核对+本人ACK流程保持。

验证：旧知识helper13项与新增5项共18/18通过，证据 `docs/evidence/r2-rag-generative-20261106/d-knowledge-unit.log`；Console vue-tsc通过 `d-console-types.log`。新增 `tests/browser/r2-rag-generative-knowledge.test.mjs` 两项routed契约已语法检查，覆盖不可用模型阻断/神经依赖锁定和v4生成证据/显式挂载/切换清理，交父agent在集中fixture执行。该routed测试使用HTTP替身，仅证明页面契约；实际模型和完整业务主线由父agent统一真UI验收，不沿用本报告冒称已验。
