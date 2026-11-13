# G：本地预训练RAG独立安全复核

独占新增`services/runtime/tests/test_r2_rag_neural_security.py`，只读审查模型适配、锁、显式索引API、检索/质量与共享读取发布接线；未改作者生产代码、未启动服务、未提交推送。

## 审查与发现

已确认模型来自固定source lock、逐文件SHA256与精确运行库版本，CPU ONNX及本地Tokenizer，不在推理阶段下载或执行remote code；warm inference cache之前仍校验模型文件。预训练模型绑定进入不可变索引、search、pipeline及报告重算；缺模型不能降为特征哈希或规则检索。Rerank输出是可正可负的raw logit，排名合法性不能依赖概率区间。

独立发现source lock仅校验protocol时可能因缺embedding/reranker/spec字段触发KeyError，模型目录接口返回非受控500。已交父agent修复统一lock形状/manifest校验与NeuralModelError，新增两项真实签名HTTP请求分别验证缺模型spec/空spec返回503且无路径或trace泄漏。该检查模拟源码锁配置损坏，不冒充业务流程。

## 专项边界

- 真实预训练Embedding与Cross-Encoder在热cache后切换缺失model root仍拒绝；不沿用旧向量/旧logit冒充当前模型。
- 复制完整本地模型到独立临时目录后，同大小修改Tokenizer、config及ONNX权重，均必须SHA拒绝。未修改保留的`.local/rag-models`，没有hardlink后写原文件。
- 实际运行库版本漂移在热cache后拒绝。
- 当前签名主体撤权发生在模型推理之前；旧keyword配置即使本地神经模型不可用仍走原路径，不调用神经模型。
- 使用真实`/v1/messages`执行新的v3 Run后，模型目录缺失会阻止旧events/stream/inspector内容读取；已加载同batch流首帧后再失去模型，后续来源和答案不得继续下发。已发内容无法追回。
- 直接SQL修改持久预训练向量并配套伪造存储digest是明确故障注入；显式发布仍拒绝，不能借伪造匹配digest放量。
- 模型目录metadata只返回固定公开模型描述，不返回绝对目录或终端JWT。

这些签名HTTP/backend测试不是产品真实UI全链证明；后者由F/H及父agent独立验收。部署模型许可/生产索引服务与生成式大模型不属于本专项完成结论。

## 结果

最终 **11 passed / 1 既有 Starlette 弃用 warning**，严格要求实际模型且无skip；初次全通过日志`security-g-final.log`，加入临时模型副本即时清理后的最终相同11项日志`security-g-final-clean.log`。Ruff/format通过，未发现未解决的本地有界安全阻断。五个早先测试自有临时模型拷贝已移除，保留原模型未改。首轮10项中9通过，唯一失败是测试错误假设相关pair logit必为负，实际合法正logit为1.17365551；已改无关天气pair观测负logit，不修改模型或生产逻辑，不把该失败当作算法缺陷。
