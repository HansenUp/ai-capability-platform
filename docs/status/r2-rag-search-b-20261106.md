# RAG Search B：向量、混合检索和重排管线

状态：算法与来源契约完成、定向组合35通过（新增18＋既有检索17），父agent负责UI、真实Run、质量及固定候选集中验收。未提交推送，无外部模型或服务调用。

## 固定配置与兼容

原`synthetic_rag`四字段及无`search`的旧keyword行为、v1事件payload逐字兼容。新增可选严格`search={mode:vector|hybrid,vector_index_digest:<SHA256>,rerank:<bool>}`。显式null、未知字段/模式、非bool等拒绝，不能静默降为keyword。内存模型导出旧配置用`model_dump(exclude_none=True)`。

A提供不可变持久256维数值向量，B使用其完整重算校验与精确cosine排序，固定最低相似度0.05；签名feature hashing可能碰撞，因此另要求原始词元或合成概念feature存在真实交集，避免仅碰撞就冒充相关。保修/质保、期限/多久等固定概念可跨词面召回，词表版本绑定向量索引。此为公开合成特征向量基线，非预训练语义embedding或ANN。

hybrid使用实际BM25（Unicode词/中文二元词；k1=1.2，b=.75，IDF=log(1+(N-df+.5)/(df+.5))）及cosine各自取最多8候选，RRF(k=60)融合后最多8。可选重排使用词元覆盖、固定概念覆盖、连续短语匹配及极小原候选rank平分信号，明确是透明规则重排，非神经reranker；最终top_k≤3。排序平分按ordinal稳定，BM25累加词项排序避免跨进程hashseed影响。

## 来源证据

新payload schema=`local-synthetic-rag-search-v2`、algorithm=`bm25-cosine-rrf-rerank-v1`，包含完整`search`、固定`pipeline`参数、`pipeline_digest`及`stages={bm25,vector,fusion,rerank}`。每阶段只含chunk_id/ordinal/score/rank，无正文，最多8项；最终citation沿用原文档/索引/片段摘要和正文协议。vector模式bm25/fusion为空，关闭重排时rerank为空，不能伪造未执行阶段。pipeline摘要绑定模式、向量索引摘要、算法版本、固定阈值/碰撞保护、BM25/RRF参数、tokenizer、reranker及候选池上限。质量可整payload重算比对，并冻结仅元数据的来源。

当前授权、租户和全部源索引完整性检查发生在排名前；向量索引缺失、向量/摘要不一致明确RAG_VECTOR_INDEX_UNAVAILABLE/INVALID，不能退回keyword。无命中沿用明确固定回答与空citation。

## 验证与文件

独占`services/runtime/src/runtime/rag/retrieval.py`、新增`ranking.py`、新增`services/runtime/tests/test_r2_rag_hybrid.py`。

最终日志：`docs/evidence/r2-rag-search-20261106/b-ranking-tests-final.log`，35通过/1既有Starlette弃用warning。18新增包括：旧payload无变化、BM25手算公式、无词面重叠的合成同义向量召回、RRF手算、重排真实改变BM25排序、四种mode/rerank配置的阶段/最终引用绑定、哈希碰撞不命中、候选池/输出上限、缺失或篡改向量拒绝、非法与null配置拒绝。两个生产模块mypy、3文件Ruff/format及定向diff检查通过。

一次追加测试文件时产生尾部非UTF8字节导致收集失败；已仅替换异常尾部并重跑完整组合，初始日志保留，不把该失败算业务验收。UI/真实模型语义质量/全R2不由本专项结论替代。
