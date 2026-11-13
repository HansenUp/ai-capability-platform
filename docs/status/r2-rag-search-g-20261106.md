# RAG Search G：独立安全入口复核

独立只读审查本批向量持久化/完整性、BM25/cosine/RRF/规则重排、质量来源重算，以及父agent在 Runtime 发布校验和 Run 内容读取中的向量重验接线。未修改作者生产代码，没有新增未解决的本地有界主线阻断。

## 独立负向测试

新增 `services/runtime/tests/test_r2_rag_search_security.py`，使用真实 RSA/JWKS 签名身份、隔离数据库和生产 ASGI HTTP 路由。Agent 行是夹具初始化；实际回答 Run 经 `/v1/messages` 真实 runner 执行，SQL修改均是明确故障注入，不作为用户业务闭环完成证据。

- 持久向量坐标、embedding model、lexicon manifest、bool 数值被修改后，即使同时伪造存储 digest 和调用方引用，`/v1/rag/validate` 与 `/v1/rag/search` 仍完整重算后409拒绝。SQL保存NaN的非法向量同样拒绝，无检索答案或原始向量响应。
- 显式 `search:null`、未知模式、字符串伪装布尔值不能降级为keyword。缺少 `search` 的旧关键词文档即使没有向量仍按原协议授权校验，返回原四字段引用。
- 撤销消费ACL后，真实签名搜索入口先404拒绝，numeric ranking spy零调用。
- 实际v2 Run完成后篡改其依赖向量，`events`、`stream`、`inspector`均404拒绝，不能继续读取旧来源正文。对已加载同batch的流，首帧后损坏索引，后续rag来源和模型答案帧均不再发出。
- 平台管理员发布仍按当前human和向量完整性验证；坏向量返回409/RAG_VECTOR_INDEX_INVALID，Agent保持draft。管理员不是向量证据的替代凭据。

以上与A的原子上传/owner补建/CAS及完整重算专项、B算法实际改序专项、C逐stage/pipeline/配置/撤权质量发布拒绝专项相互补充，不重复累计为完整业务UI证据。来源完整重算不是签名不可篡改数据库或预训练语义质量证明；已发送给用户的内容无法通过后续撤权追回。

## 结果与边界

最终独立安全测试10项通过，日志 `docs/evidence/r2-rag-search-20261106/security-g-final.log`，Ruff/format通过。首轮9项日志保留；最终补SQL NaN入口后重跑全部10项。文件所有权仅本新增测试和本报告，无提交推送、外部模型、生产业务或常驻服务。

真实UI和固定候选复现由父agent集中记录，本报告不据后端入口负向测试预报全R2或完整生产知识平台通过。
