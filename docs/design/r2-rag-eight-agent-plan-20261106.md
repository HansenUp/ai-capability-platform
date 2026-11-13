# 本地合成RAG主线：八角色三槽

2026-11-06用户明确授权。目标：同份合成TXT通过产品上传、确定性解析切分/索引、授权固定挂载、问题检索与来源展示、显式采集、冻结评测集、实际子Run回归、质量核验和正比例发布。仅dev/SQLite、签名合成身份、确定性model-free问答；不接业务/付费/生产，不提交推送。关键词检索不宣称向量/BM25/Rerank，抽取式合成回答不宣称真实LLM质量。

|角色|独占范围|依赖及出口|
|---|---|---|
|A 文档入库|rag/models.py ingestion.py api/rag_documents.py及专项|真实有界TXT上传、持久切分索引、幂等、当前ACL、撤权|
|B 检索执行|rag/retrieval.py execution.py及专项|依赖A契约；真实查询、确定性答案/来源、无命中、摘要重验|
|C 可信质量|quality capture/datasets/regression/report及rag/quality|依赖A/B；来源冻结及实际回归、撤权不放行|
|D 知识库产品页|新增RagKnowledge.vue及helper/测试|依赖A；文件选择上传、解析索引状态、权限、检索试验与挂载交接|
|E Agent与来源产品接线|Builder/Chat/Run相关独占文件|依赖B/D；固定索引挂载、实际Run来源可读与评测交接|
|F 端到端验收|新增RAG真UI测试、fixture局部|依赖A/B/C/D/E；不以API/DB代办业务，正常及无命中/撤权出口|
|G 独立安全审查|只读实现及新增独立负向测试|依赖A/B/C；身份/租户/摘要/撤权/旧质量报告，发现交作者修复|
|H 独立主线复核|只读产品/证据及验收映射|依赖产品可运行；核对真实闭环、截图/来源、范围限制|

调度：先A/B/C并行，释放槽后按契约就绪安排D/E/F，再G/H；全程最多3子agent，无嵌套子agent。父agent负责共享main/router/nav/runner/发布接线、迁移、SDK、候选快照、统一回归与全局记录。每个文件唯一作者；同文件修改先协调。所有作者只定向验证，最后父agent集成，未验不标完成。

当前基线：前批本地纯文本质量主线已验；RAG只有Mock knowledge.search和全文资源挂载。RAG formal capture/regression尚被拒绝。本批不沿用旧通过数证明新源码。
