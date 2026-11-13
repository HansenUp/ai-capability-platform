# C：预训练Embedding/神经重排质量来源

结论：真实本地预训练模型的三模式质量来源链已通过专项；父agent仍负责最终新库真实UI、集中回归和固定候选验收。本报告不将后端HTTP专项等同产品真实UI或R2整体完成。

## 交付

独占生产修改`services/runtime/src/runtime/rag/quality.py`：v3范围为`local-pretrained-embedding-neural-rerank-source-hash-and-exact-extractive-answer-v3`。旧纯文本/v1关键词/v2合成向量scope及发布policy hash不变；`quality/report.py`已有调用该helper，无需修改。

质量路径对实际检索完整payload重算；v3 pipeline中的不可变模型manifest、索引、配置、推理参数及各阶段分数/顺序因此一并冻结并重验。metadata去citation正文/filename，保留模型/阶段元信息；cross-encoder负logit合法，不按正分规则过滤。该scope不是生成大模型回答、通用语义正确性、faithfulness或召回率评分。

新增`services/runtime/tests/test_r2_rag_neural_quality.py`，真实签名HTTP上传→神经索引构建→实际源Run→显式固化→冻结集→不同实际child Run回归→report/check_release，覆盖vector、hybrid、hybrid+neural-rerank。随后篡改各非空stage的score/rank/ordinal/order、pipeline/search，验证报告和发布拒绝；热推理cache后指向缺失模型目录，仍拒绝；持久神经索引损坏及当前文档撤权亦不能放行。没有替换Embedding/重排输出，没有合成fallback。

## 实际验证

父agent以显式`RUNTIME_RAG_NEURAL=1`、本地真实权重路径、`RUNTIME_RAG_REQUIRE_MODELS=1`执行：本文件4项（3种实际质量链＋scope兼容）及A模型10项合计 **14 passed、0 skip、1既有Starlette warning，54.27秒**。证据`docs/evidence/r2-rag-neural-20261106/quality-models-actual-final.log`。模型文件摘要/固定版本及CPU推理由A报告另证，不把14项全部记为C新增测试。

C另定向复验既有capture/datasets/regression/report及新scope：**59 passed、3 actual-neural deselected、1既有warning**（9.06秒），证据`c-legacy-quality-final.log`。三actual项已在上述严格模型组合实跑，此处只是避免重复大模型文件I/O；不把deselected写为模型覆盖。独立四scope与旧policy hash检查、quality.py mypy、Ruff/format亦通过。

## 失败历史与边界

最初pytest收集恰逢父已引用但B尚未落`api/rag_neural.py`的并行窗口，ImportError，不计业务结果。实际模型首跑缺显式neural开关，随后旧合成向量测试的大量重复“无真实业务数据”filler及混主题“保修期限配送”query在真实模型的0.3阈值下无合格向量候选，导致3项失败；原日志`quality-c-actual.log`、`quality-c-actual-profile.log`保留。

父agent仅把测试资料改为短自然合成保修文档，问题改为“这台机器坏了可以免费维修多久？”，未改产品阈值、推理、授权或质量断言。代表性场景最终通过不证明模型对所有同义表达或业务语义都有效；检索质量仍须更大、多样、人工标注数据集评估。问答仍为来源摘录，预训练模型用于Embedding与pair神经重排，不冒称本地生成大模型。

未修改共享入口、SDK、数据库或其他作者文件；测试fixture最终由父agent接管修正并集中验证。未提交推送。真实UI首轮三模式已由父报告通过，最终新库及固定候选结果以统一验收报告为准。
