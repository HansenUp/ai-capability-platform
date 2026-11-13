# 本地预训练Embedding与神经重排：八角色三槽

2026-11-06用户授权下载公开模型用于本地测试，并接入既有RAG完整主线。模型选择先核对原始模型卡、许可证、可固定revision和本机ONNX CPU可运行性。权重保存在.local/rag-models（忽略入库/归档），源码锁记录revision/逐文件SHA256/推理参数；推理仅本地文件，不能隐式下载、remote-code或回退合成算法。

|角色|唯一作者范围|依赖与交付|
|---|---|---|
|A 模型准备与推理|neural_models.py、prepare脚本、模型lock及专项|核验/下载真实预训练多语Embedding与crossencoder、CPU真实推理、逐文件锁与失败关闭|
|B 神经索引/检索|models/ingestion/retrieval、neural_index、api/rag_neural及专项|依赖A；显式不可变预训练索引、真实cosine/BM25/RRF/神经score、v3模型来源证据|
|C 可信质量|rag/quality、必要report及专项|依赖A/B；实际模型重算、固化冻结/真实子Run/report/publish，坏模型/索引/撤权拒绝|
|D 知识库产品|RagKnowledge/rag-knowledge及模型索引组件/专项|模型可用性、显式建神经索引、模型模式选择/阶段/错误/未知恢复|
|E Agent来源接线|AgentBuilder/rag-agent-flow/RagSources及专项|hint仅提示、显式固定模型与索引、实际神经阶段与来源展示，旧模式兼容|
|F 真UI验收|新neural launcher/UI test/证据|真实文件上传→神经索引→模式挂载→实际模型Run→评测回归发布及撤权|
|G 独立安全|独立负向测试及只读审查|权重hash/revision/tokenizer篡改、路径/缺依赖/非法配置/无fallback、权限和发布|
|H 独立主线|只读审查、必要页面契约、实际图像报告|主线及模型能力表述、normal/unknown/late responses、实际模型与mock证据区分|

先A/B/C；槽释放后D/E/F；再G/H，最多3子agent，无嵌套。父agent独占0022迁移、共享main/validation/execution、质量UI/SDK、依赖声明、全局状态与统一固定候选。模型下载仅A执行，避免并发写权重；权重与摘要锁保留本地以便复测，不随临时数据库清理。

新search.neural显式绑定embedding_digest/reranker_digest与neural_index摘要；v3绑定真实模型manifest和各阶段结果。旧keyword/特征哈希/规则模式默认不变，absence兼容，非法/缺失/损坏神经资源拒绝不能静默降级。回答仍为证据摘录，不宣称接入生成式LLM或完成语义质量评分。生产/真实业务/付费推理/提交推送仍不执行。
