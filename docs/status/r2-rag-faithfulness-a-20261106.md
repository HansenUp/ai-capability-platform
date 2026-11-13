# A：本地真实NLI模型与语义推理（2026-11-06）

主线核对：生成式问答与发布上一批已通，本批补充“引用编号/数字集合不足以判断文本支撑”的质量缺口，未扩生产或新产品域。A只负责新semantic_models.py、模型锁、显式prepare CLI和专属测试；质量政策/报告/页面由其他角色负责。

模型采用官方[MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli](https://huggingface.co/MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli)，MIT，固定revision 0a71e92a985b6e1ad1828cf67ce9c459639c1dca。作者原生ONNX FP32 6层，428,127,016bytes模型与17,082,854bytes tokenizer，另配置及README共4文件445,217,532bytes。不是Embedding相似度或生成器自评；三标签顺序由官方config固定为entailment/neutral/contradiction，输出真实logit softmax。

官方模型卡描述多语MNLI/XNLI训练，报告XNLI中文约0.721，意味着小型NLI会误判；该数值属于作者基准，不是本地本批准确率，也不能把softmax当真值概率。若来源不支持/模型不确定，业务政策须拒绝或标unknown，不能以阈值调优掩盖错误。实际数字、实体、否定等观察保留在model-actual-smoke.json，不外推通用正确性。

锁docs/models/rag-semantic-model.json固定revision/逐文件SHA与依赖ORT1.31.0、tokenizers0.23.3、numpy2.5.4；CPUExecutionProvider单线程，完整pair最多512token，超限拒绝，绝不截断来源。infer_many接受1..64pairs，首尾各一次完整size/SHA核验，reuse session/tokenizer，固定单pair tensor形状、8位分数，避免同批其他pair的padding改变末位评分摘要。热cache同样核验，不按mtime/stat豁免。session和tokenizer由同一次核验的实际字节构建，runtime无下载、remote-code、pickle、网络调用或词面fallback。

public_manifest/verify_model/model_catalog/infer/infer_many为稳定接口；RUNTIME_RAG_SEMANTIC_ROOT默认.local/rag-models/semantic。prepare_rag_semantic_model.py只有显式--download才以固定HTTPS路径下载并核验，缺省离线检查。权重保留本地，不入源码归档；strict测试RUNTIME_RAG_REQUIRE_SEMANTIC=1时缺模型失败，不以skip算实际通过。

最终下载完成，官方LFS SHA逐项通过，分段临时目录已删除。实际strict专项16/16通过、0skip、1已知Starlette warning；其中11契约、5实际模型项，包含完整pair超限拒绝、热cache换root/依赖版本漂移以及相同pair独立于batch同伴的实际重推理一致性。Ruff/mypy及prepare缺省离线复验通过，证据models-a-actual-final.log、models-a-ruff.log、models-a-mypy.log、models-a-offline-verify.log。首次3条契约测试因错误消息regex与实现措辞不一致而失败，已改断言受控code，旧日志保留，非产品模型失败。

实际10pair冷1.371秒、暖0.526秒（均含首尾完整SHA），实际结果与manifest见model-actual-smoke.json。支持改写entailment .988396，否定contradiction .994539、错数字 .972202、错实体 .830501、错关系 .937372；不是人工分数。已知限制：保修/质保服务的同义改写只给entailment .480375，应由固定政策判unknown而拒绝，不能降低阈值硬过。无关天气给contradiction .779632而非neutral，表明三分类会误判，虽仍不构成support。所有case分数完整保留，不将这些观察当总体准确率或校准概率。

最终manifest 3339822b2b876aaff3e840da4a93bbf13eff770293d1616a7dd8f85de8a49e58，4工件445,217,532bytes保留.local/rag-models/semantic。下载/准备未接业务，推理仅CPU本地；无额外Python安装或常驻进程。A文件交回父agent供集中集成验收。
