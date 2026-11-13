# A：本地合成数值向量索引（2026-11-06）

已实现真正的256维数值向量、持久索引和精确余弦检索primitive，供B混合/重排及C质量链使用。范围为显式dev/SQLite/签名合成用户profile；没有调用真实模型、网络服务、安装依赖、提交或推送。

## 向量契约

- 模型标识`synthetic-feature-hash256-concepts-v1`：ASCII词和中文2gram词元经稳定SHA256 signed feature hashing映射到256维，以L2归一化存储，坐标固定round12。采用7组显式合成概念同义词（如保修/质保、期限/多久）补充加权特征，词表摘要进入manifest。
- 这是离线数值向量基线，**不是预训练embedding或通用语义理解**。精确余弦搜索不是ANN服务；hash碰撞和词表外语义不足是明确边界，不能把合成同义命中当生产召回效果证明。
- `build_index(document_id,version,source_digest,chunks)`绑定document/version、既有TXT index_digest、model/dimensions/lexicon_digest、完整chunk ID/ordinal/SHA及真实坐标。
- `verify_index(document,chunks,expected_digest=None)`完整重算各向量及manifest后做canonical JSON SHA比较，拒绝缺失、未知模型、坐标/片段/词表/维度/摘要变化，包括bool与非有限数。抛`VectorIndexError`，code为`RAG_VECTOR_INDEX_INVALID`或`RAG_VECTOR_INDEX_UNAVAILABLE`。
- `rank(index,query)`仅用于已授权、已完整核验索引，返回positive cosine的`chunk_id/ordinal/score`，按分数和ordinal稳定排序。`concepts/features`向B提供可解释重排特征。
- `verify_for_reference(session,document,expected_digest)`为内部完整性helper，不授消费权限，调用方须先授权；发布/旧Run读等入口由父agent整合。

## 入库与兼容

RagDocument新增nullable `vector_index` JSON与`vector_digest` String64；迁移0021由父agent编写。JSON采用none_as_null保证旧对象显式补建CAS语义。原正文切分/index_digest不变，旧无向量文档仍可用旧关键词路径。

合成TXT上传同事务写正文、chunks和完整向量索引；响应只增加`vector_index_digest/embedding_model/embedding_dimensions`安全metadata，不返回坐标。owner可显式POST `/v1/rag/documents/{id}/vector-index`补建旧索引：先当前消费授权及正文完整性核验；旧索引为空时CAS写入并审计，存在则只核验/返回，损坏不覆盖。上传者不自动绕过撤权；非owner即使可消费也不能补建。

文件独占：`rag/models.py`、`rag/ingestion.py`、`api/rag_documents.py`、新增`rag/vectors.py`及`test_r2_rag_vectors.py`。未修改共享main、runner、迁移、SDK和全局状态。

## 定向验证

最终命令：`pytest test_r2_rag_vectors.py test_r2_rag_ingestion.py -q`：**31 passed，1既有Starlette弃用warning**（新增15＋既有16）；日志`docs/evidence/r2-rag-search-20261106/vectors-a-final.log`。

覆盖真实数值单位范数、零向量、无字面词重叠的显式同义概念、坐标实际余弦与负向剔除、稳定同分排序、8种manifest/坐标篡改、缺失及错误摘要、真实签名HTTP上传/持久化/幂等补建、非owner拒绝、旧文档补建、不覆盖损坏索引和撤权owner拒绝。

4生产模块mypy通过（`vectors-a-mypy.log`），5文件Ruff/format通过。完整UI/混合排名证据/质量发布及固定候选由父agent统一验收，未以本专项通过冒充全链完成。
