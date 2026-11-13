# A：本地预训练Embedding与神经重排模型

已下载并实际运行两个官方Apache-2.0模型的固定revision和arm64 qint8 ONNX：

- sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2，revision `e8f8c211226b894fcb81acc59f3b34ba3efd5f42`，384维，attention-mask mean pooling + L2，官方max_seq_length=128。
- cross-encoder/mmarco-mMiniLMv2-L12-H384-v1，revision `1427fd652930e4ba29e8149678df786c240d8825`，真实query/passage cross-encoder raw logits，max_length=512。

来源为[官方Embedding模型卡](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2)和[官方多语种Cross-Encoder模型卡](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1)。前者含50种语言与384维/mean pooling说明，后者列中文等15语言与Apache许可。最初建议的Xenova reranker仓库不存在，未使用不明替代；最终两个模型均从官方仓库固定revision下载，不执行remote code/pickle。Python本机CA校验失败后改用系统curl正常TLS验证，没有关闭证书验证。

权重与tokenizer/config/模型卡保留在`.local/rag-models/{embedding,reranker}`，由父agent排除git/候选源码；锁`docs/models/rag-neural-models.json`记录每文件size/SHA256、模型revision、量化、推理依赖精确版本、截断与pooling。大文件对照官方LFS SHA，其余小文件从固定revision实下载计算SHA。Embedding manifest `d84a17f8b7552015cfdf450290ac7c5d4eb09936a5c7cd176a583733fc6a0501`；reranker manifest `8d628ca82e7e29cdfea93dd07eda9f8421b5550fad1bbad9ecbcfcdfc625d672`。

`runtime/rag/neural_models.py`仅离线文件推理，默认CPUExecutionProvider、单线程，显式关闭ORT遥测事件；无模型下载/安装/网络调用、无合成fallback。每次调用重读校验当前文件SHA与依赖版本，再允许按root/manifest/text缓存推理结果。新session/tokenizer由已验同一批字节构造，不在hash之后另读未验模型文件；缓存不豁免文件完整性。输出round8，精确CPU/ORT/tokenizers/numpy版本纳入manifest。`RUNTIME_RAG_MODEL_ROOT`允许冻结源码显式使用外部同一份权重且仍校验冻结锁，不fallback工作区源码。

截断明确为right/longest-first：Embedding128 token，reranker512 token；现有512字符chunk可能只部分进入模型，不能声称全文都被编码。推理batch/文本长度有界。神经raw logits可为负，B按原始logit降序排序，不将负logit丢弃为无结果，也不把分数当作概率。

可复验准备：`.venv/bin/python scripts/prepare_rag_neural_models.py --download`显式下载并验锁；去掉`--download`仅离线验证。运行时不自动准备模型。现有环境已有onnxruntime1.31.0/tokenizers0.23.3/numpy2.5.4，无需安装torch或transformers。准备日志首次ORT import有本机设备ID持久化失败warning，未导致推理失败，适配器关闭之后的遥测事件；不将该warning当业务完成证据。

实际冷推理证据`model-actual-smoke.json`：中文“这台机器坏了可以免费维修多久？”与“设备保修期限为三十个月。”cosine约0.349，高于无关天气段约-0.092；真实crossencoder相关logit约-1.56，高于无关约-9.67。清推理cache后实际ORT.run，无手写概念词表替代。

定向`RUNTIME_RAG_REQUIRE_MODELS=1 pytest test_r2_rag_neural_models.py` **10 passed**，1既有Starlette warning；缺模型在REQUIRE模式直接fail，普通开发可skip实际模型三项。覆盖真实中文embedding/神经排序、manifest改绑、缺失/损坏与依赖版本变化拒绝、有界输入。生产模块mypy通过，三文件Ruff/format通过。报告及证据不代表产品全链已验，B/C与父agent负责索引、来源、质量/发布及真实UI集中集成。

A独占4源码/锁文件与此报告/专项测试；未改共享入口、迁移、依赖清单或全局状态，未提交推送，未接真实业务/付费模型/生产。
