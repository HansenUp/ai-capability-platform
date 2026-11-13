# RAG search E：Agent配置与持久来源展示

已交付Builder显式固定检索配置、旧keyword兼容、v2持久来源与各阶段展示。不是单独算法通过，也不代替父agent真实UI集中验收。

## 产品契约

- 知识页query仍是提示；v2必须同时包含rag_mode=vector|hybrid、rag_vector_digest=SHA256、rag_rerank=true|false。旧四项query不增加search，null/部分配置拒绝。
- Builder“核验知识库传入版本”先按当前签名用户核对Console身份，再授权读回doc与向量摘要；显式“应用所选RAG索引挂载”再次读取同一固定版本/向量摘要，保存继续服务端验证。
- “Agent RAG检索模式”可选keyword/vector/hybrid；“Agent RAG启用规则重排”仅非keyword可见。选择不修改配置，显式应用后才进入表单。已保存或复制配置的控件沿用原模式，不自动升级或降级。
- 文档、模式、重排变化撤销当前核验，身份/路由/token变化清目录及旧引用。旧配置在未显式应用之前仍保留，提示区显示实际表单配置。
- RagSources仅读取当前授权持久rag.retrieved；v1照旧，v2显示实际模式、向量索引摘要、流水线摘要和BM25/向量/RRF/规则重排各阶段，复用D的RagSearchStages组件。阶段候选ID/有限正分数/rank/ordinal严格校验，拒绝重复、越界、额外正文与最终引用不符合阶段前缀的响应。

## 唯一作者文件

AgentBuilder.vue、rag-agent-flow.ts、RagSources.vue、rag-agent-flow.test.mjs、browser/r2-rag-agent-handoff.test.mjs。共用阶段组件与类型由D独占，E未修改D文件；未修改QualityWorkbench/shared入口/SDK/全局状态。

## 验证

- helper 7/7通过：旧keyword兼容、完整query提示、严格search、v2 stage故障及来源授权前置。
- Console vue-tsc通过（e-types-final.log）。
- routed browser契约在旧2项上新增v2显式模式/绑定/变更核验失效1项，node --check通过；实际浏览器由root集中执行，不能将未运行契约当通过。

证据目录docs/evidence/r2-rag-search-20261106/；无提交、推送、真实业务或模型调用。范围仅本地特征哈希+合成概念词表、精确cosine、BM25/RRF和规则重排，不宣称神经重排/预训练语义embedding。
