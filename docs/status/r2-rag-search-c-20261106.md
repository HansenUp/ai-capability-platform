# RAG 检索升级 C：正式质量来源与发布核验

已交付本地合成向量、混合检索及规则重排的正式质量链专项。生产改动仅 `runtime/rag/quality.py`、`runtime/quality/report.py`；新增 `services/runtime/tests/test_r2_rag_search_quality.py`。没有修改共享 runner、迁移、SDK、UI、全局清单或其他作者文件，没有提交推送。

## 证据契约

既有正式链路在预览、固化回执、冻结、回归证据、报告和服务发布检查时，均从当前授权的不可变文档重新调用 `retrieval.search_document`。v2 完整 payload（search 配置、pipeline 描述/摘要、BM25/数值向量/RRF融合/重排各阶段候选ID、ordinal、score、rank，以及最终来源与答案摘要）与真实 Run 中唯一 `rag.retrieved` 精确比较，检索事件必须在唯一最终响应之前。仅答案相同不构成发布资格。

原 metadata 投影保留这些有界数值阶段及算法绑定，去除 citation.text 和 filename；完整 payload 已被权威重算，不允许客户端把任意阶段声明作为证据。冻结案例保留相同元数据并进入 dataset_digest，当前 ACL、向量索引摘要和实际向量完整性继续由 A/B 的授权与重算原语保证。报告无用户 JWT 时仅接受当前 report owner 显式 subjects 授权，不伪造角色/组许可。

新增 `evaluation_scope=local-synthetic-extractive-vector-hybrid-rule-rerank-source-hash-and-exact-answer-v2`。旧 keyword scope 与纯文本 scope 不变，原 policy 内容及其哈希不因本次新增检索模式变化。该声明只说明确定性数值检索/规则重排来源及精确摘录答案验证，不代表预训练语义 embedding、神经重排、faithfulness、召回率或真实模型质量评分。

## 定向验证

最终命令组合：

`pytest test_r2_rag_search_quality.py test_r2_rag_quality.py test_r2_quality_capture.py test_r2_quality_datasets.py test_r2_quality_regression.py test_r2_quality_report.py -q`

**77 passed，1 条既有 Starlette 弃用 warning**。日志 `docs/evidence/r2-rag-search-20261106/c-quality-final.log`。其中新增 4 项（3 个真实完整链参数场景与 1 个旧策略兼容检查），原 73 项保持通过。

三场景分别为 vector、不重排 hybrid、重排 hybrid。均通过真实 RSA/JWKS 签名 HTTP 上传（实际持久化向量）、`POST /v1/messages` 源 Run、预览/确认固化、HTTP 创建及冻结数据集、HTTP 启动实际不同 child Run 回归、报告资格及服务发布检查。测试中的 Agent 候选行由隔离测试夹具创建；这是后端组合验收，不冒充产品 UI 全链。低阈值仅专项 monkeypatch，没有修改部署默认值。

每场景实际执行后，逐一篡改每个非空 stage 的 score/rank/ordinal，以及多候选阶段顺序、pipeline_digest、search.rerank，保持原答案不动，报告与发布检查仍拒绝；恢复原事件后重新通过。随后修改已持久化索引的 embedding_model，即使答案和事件未变也拒绝；恢复索引并撤销文档授权后，报告及服务发布继续拒绝。

两个生产模块 mypy 通过（`c-mypy.log`），三个目标文件 Ruff/format 通过。首轮仅发现测试本地未使用变量与长行，已修复；初始 4 项功能检查也通过。完整真实 UI、SDK 与固定候选由主agent统一集成验收，本报告不以定向通过宣称整批最终完成。
