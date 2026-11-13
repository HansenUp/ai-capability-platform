# B：本地预训练Embedding及神经重排管线

状态：代码、实际模型定向验证完成；真实UI与固定候选由父agent集中验收，不据本报告冒称全批完成。未提交推送，无在线推理或真实业务调用。

## 交付

独占rag/models.py、ingestion.py、retrieval.py，新增rag/neural_index.py、api/rag_neural.py及test_r2_rag_neural_pipeline.py。RagDocument新增nullable neural_index/neural_digest，与旧vector_index字段独立；迁移0022由父agent负责。旧keyword v1及hashvector v2配置/事件保持，SearchConfig省略neural时序列化不新增null，显式neural:null/可变标识拒绝。

GET /v1/rag/models仅当前签名human的本地模型目录；POST /v1/rag/documents/{id}/neural-index无body，需要当前ACL和owner，显式真实CPU embedding生成不可变索引，最多16个既有TXT片段。旧索引缺失可建，已有部分或坏索引拒绝覆盖；CAS防并发覆盖，审计只含摘要和模型绑定。metadata返回neural_index_digest、embedding_manifest_digest、reranker_manifest_digest，不暴露本地路径或向量正文。

search.neural={embedding_digest,reranker_digest}明确绑定A下载的两个模型manifest，vector_index_digest指向独立神经索引摘要。新schema local-pretrained-rag-v3、algorithm pretrained-onnx-cosine-rrf-neural-rerank-v1；实际cosine、BM25/RRF及预训练cross-encoder raw logits各阶段至多8项，最终引用3项。负logits仍正确降序排名，不沿用旧正分过滤。固定cosine阈值0.3是本地代表场景策略，不承诺通用相关性准确率；无词元交集限制，因此真正语义召回可运行。

来源pipeline保存完整不可变模型manifest（模型revision/每文件hash/tokenizer、mean pooling、128/512 token最长输入及右侧截断策略）、search、算法参数及pipeline_digest；最终citation仍绑定原文档和片段hash。verify_index按当前模型文件完整性校验并重新计算真实Embedding（A适配有绑定manifest/text的有限缓存，缓存命中仍检查文件），比较全部存储向量/模型与预期固定摘要。索引改数值并伪造新digest仍被旧固定引用拒绝；不能降级为合成向量或规则重排。

仅RUNTIME_RAG_NEURAL=1+dev/SQLite+强制用户JWT开启。模型缺失/损坏或推理异常转换为NeuralIndexError(RagError)，由父共享发布/读取校验失败关闭。答案仍确定性摘录，预训练模型用于检索/重排，不把它冒称生成式LLM或语义质量评审。

## 实际验证

b-pipeline-initial.log：**41 passed**、1既有Starlette弃用warning；包含新增6项与旧检索35项，全部实际模型已就绪，无模型缺失跳过。三种mode/rerank组合实际CPU Embedding→持久索引→真实余弦/融合/神经logits→来源payload，重复重算一致；SQL向量+匹配伪造digest拒绝。真实签名HTTP验证owner先行、显式构建、相同索引幂等、目录modelmanifest匹配；另校验负logits与非法/null模型配置不能降级。

b-pipeline-actual.log另定向复跑6项全部通过，范围同上而非额外累加。5生产模块mypy与6目标文件Ruff/format通过。父agent须将actual模型权重依赖显式提供固定候选，权重不会纳入源码归档；没有模型环境下新增4个实际模型测试明确skip，不能将这种skip冒称实际通过。
