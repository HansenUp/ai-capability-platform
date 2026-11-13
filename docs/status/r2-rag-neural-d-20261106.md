# D：预训练知识检索产品入口

本任务完成知识库页面预训练模型可用性读取、模型描述投影、显式真实Embedding索引构建、预训练/合成来源选择、问答阶段展示和未知写恢复。当前不将页面契约替身计作真实模型验收，实际ONNX与完整业务链由父agent集中执行。

## 产品路径与契约

已有签名human应用身份→上传/选择合成TXT→读取本地预训练模型→显式构建预训练索引→检索模型来源选pretrained→检索模式选vector/hybrid→可启用神经重排→检索知识→前往Agent配置并挂载。

按钮/标签稳定为`读取本地预训练模型`、`显式构建预训练索引`、`检索模型来源`（synthetic/pretrained）、`检索模式`（vector/hybrid）、`启用神经重排`。旧synthetic来源保留keyword与规则重排，不自动升级。

神经引用绑定neural_index_digest与embedding/reranker_manifest_digest；Builder交接query新增rag_embedding_digest/rag_reranker_digest，rag_vector_digest承载neural索引摘要，仅资源提示，不携token或正文。v3完整模式/两模型摘要/阶段/最终引用严格匹配；v3 rerank接受有限负数或零的rawlogit，其余阶段仍正分数。共享RagSearchStages新增可选neural属性，标题明确神经重排，旧调用保持规则语义。

神经索引未知结果保留原scope/document/source及两模型摘要，重读原文档并向validate显式核验同模型引用后才允许本人ACK；404、模型不符或校验失败均保留锁，不重投。身份/来源/模式/问题/文档变化继续generation+searchEpoch保护，晚到/ABA不能恢复旧来源和挂载资格。

## 如实范围

模型目录只投影公开model_id/revision/manifest_digest/维度/推理参数，不显示本地路径或未授权正文。页面明示Embedding128token截断、attention-mask mean pooling/L2及Cross-Encoder512token截断/rawlogit；512字符片段并非全部进入模型。预训练索引限1–16片段；不可用/损坏资源不静默回退。回答仍为来源摘录，不宣称生成式LLM或语义质量评分。

## 验证

- 既有helper加3新场景：13/13通过；涵盖两模型固定交接、预训练keyword拒绝降级、负logit/坏分数/模型不符拒绝、目录路径投影。
- Console vue-tsc通过，日志d-types-final.log；diff check通过。
- 新增r2-rag-neural-knowledge.test.mjs两项routed页面契约已node --check：负rawlogit显示与完整模型hint、未知神经构建404恢复不解锁/不重投。尚待父agent集中浏览器执行，不计通过。
- 专属文件：RagKnowledge.vue、rag-knowledge.ts、rag-search-stages.ts、RagSearchStages.vue、rag-knowledge.test.mjs、新neural knowledge browser test；未改共享router/CSS/质量/SDK/全局状态，未提交推送、无后台服务。
