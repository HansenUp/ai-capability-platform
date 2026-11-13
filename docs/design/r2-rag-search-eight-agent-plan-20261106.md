# RAG向量、混合检索与重排：八角色三槽

2026-11-06用户授权，沿用本地合成RAG完整主线。目标为本地真实数值向量检索、BM25与向量RRF融合、确定性规则重排，产品内选择并固定算法配置，实际Run来源/各阶段结果、评测冻结/真实回归及发布重验全链可复现。

范围：dev/SQLite、签名合成身份、UTF8 TXT、单文档固定版本、model-free摘录；固定256维特征哈希+版本化合成概念词表不是预训练语义embedding；精确cosine扫描不是ANN数据库；规则重排不是神经cross-encoder。真实业务、付费/外部模型、生产、提交推送仍不执行。

|角色|文件唯一所有权|依赖与完成出口|
|---|---|---|
|A 向量索引|rag/models.py ingestion.py vectors.py api/rag_documents.py及专项|固定数值向量持久化/摘要、上传原子生成、旧文档显式补建、坏索引拒绝|
|B 混合与重排|rag/retrieval.py ranking.py及专项|依赖A；cosine、BM25、RRF融合、规则重排的实际阶段/最终来源及确定性绑定|
|C 可信质量|rag/quality.py quality/report.py及必要质量模块/专项|依赖A/B；v2来源全部重算、冻结配置/阶段、实际子Run回归、篡改/撤权发布拒绝|
|D 知识检索产品|RagKnowledge.vue rag-knowledge.ts及专项|依赖A/B；UI选择向量/混合/重排、展示各阶段、旧索引补建与明确异常|
|E Agent及来源接线|AgentBuilder.vue rag-agent-flow.ts RagSources.vue及专项|依赖B/D；hint不授权、显式固定search配置、实际Run阶段及来源展示|
|F 真UI验收|新增RAG search主线test及必要fixture增量|依赖产品；vector/hybrid/rerank实际问答来源→固化冻结→回归→发布，正常与负向出口|
|G 独立安全审查|只读实现及独立负向测试|索引/参数/score/order/pipeline篡改、授权与旧v1兼容，不自行改作者文件|
|H 独立主线复核|只读产品/证据及独立页面契约|实际看图、核对UI全链、来源阶段与能力表述，区分mock页面和真实业务|

先A/B/C，槽释放后D/E/F，再G/H；任意时刻最多3子agent，无嵌套。父agent负责0021迁移、共享validation/执行/发布接线、质量UI、SDK、原型清单与全局状态、固定候选和统一验收。旧keyword v1配置及事件保持兼容，不能将新增默认参数偷偷改写旧质量证据。新v2绑定search/vector_digest/算法固定版本/阶段及最终来源，不能只答案一致就放行。

统一出口：新合成文档通过真实UI选择vector、hybrid及rerank，正式Run可核验实际阶段；固化冻结及实际子Run使用同配置，质量报告重算后才发布。无命中、撤权、损坏索引或伪造stage均不能冒称通过。历史证据目录只读；所有新UI输出强制独立本批目录。
