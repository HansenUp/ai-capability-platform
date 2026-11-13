# E：预训练RAG Agent挂载与实际来源

已完成：Builder显式选择本地预训练Embedding/神经重排，知识页query仅作提示，读取当前签名human及Console身份一致后读取文档，匹配固定neural_index_digest和两个模型manifest摘要，再显式应用保存；不自动建索引、不自动发业务写入或降级。模型来源、模式、重排选择改变会撤销原核验，绑定请求捕获选择签名防晚到配置误用；身份/令牌/路由继续沿原generation保护。

RagReference支持严格可选search.neural，缺失仍旧v1/v2，显式null/部分提示/非法摘要拒绝。RagSources接受v3持久来源，核验模型manifest与search绑定、模型revision、阶段最终来源前缀和rawlogit数值。神经重排允许负/零分，其他stage仍为正且有界。模型manifest放在可展开详情中，展示CPU ONNX、Embedding128 token/mean+L2与crossencoder512 token截断限制，回答仍为摘录、不声称生成式LLM。

独占文件：AgentBuilder.vue、rag-agent-flow.ts、RagSources.vue、rag-agent-flow.test.mjs和browser/r2-rag-agent-handoff.test.mjs。D共享RagSearchStages.neural已经接收，父拥有质量UI、SDK与共享后端，未修改其文件。

验证：helper 9/9通过（含模型提示部分绑定、v3负logit、模型manifest不匹配拒绝），Console vue-tsc通过；新增第4项routed v3显式挂载浏览器契约node --check通过，待父集中执行。未将mock页面契约当成真实模型业务链；实际完整UI、固定候选及模型推理由父统一验收。证据e-helper-tests.log、e-types-final.log。未提交推送。
