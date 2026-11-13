# 用户提供的远端模型验证

2026-11-10用户明确授权三个服务用于项目功能验证，仅发送合成数据。原本地模型与历史报告保持；不将远端服务声称为锁定的本地权重或生产准入。

后续最新结果：已加载Git忽略的`.env.local`，compact-v4语义规划及人工确认保存已接产品，新独立R03文本Agent完成真实Run/新评测/人工10到0，见[统一验收](../status/semantic-save-mainline-acceptance-20261110.md)。此前失败与下述适配历史保留；远端向量/重排仍不能据此声称RAG整链通过。

| 能力 | 基地址 | 请求模型 | 实测 |
|---|---|---|---|
| 生成 | `http://112.49.20.157:8085/v1` | `Qwen/Qwen3.8-27B` | chat/completions成功 |
| 向量 | `http://112.49.20.157:8085/qwen3embedding8b/v1` | `Qwen/Qwen3-Embedding-8B` | embeddings成功，4096维 |
| 重排 | `http://112.49.20.157:8085/qwen3rerank8b/v1` | `Qwen/Qwen3-Reranker-8B` | rerank成功；models路由404 |

密钥仅由启动环境提供，仓库不存储。配置项见 `external-validation.env.example`；生成、向量、重排各自具有独立API_KEY变量，不能将示例空值误作已配置。显式开启验证开关与精确origin白名单才允许请求。使用已有 `runtime.net.client`，禁止重定向携带凭据，未知结果无自动重试。

安装项目依赖并配置环境后执行：

```sh
.venv/bin/python scripts/verify_external_validation_models.py --env-file .env.local --output /tmp/external-model-receipt.json
```

向量服务响应的模型标识为 `/data2/models/Qwen/Qwen3-Embedding-8B`，与请求名不同。首轮适配器因此严格失败，保留 `docs/evidence/remote-validation-20261110/adapter-smoke.json`。后续用显式 `RUNTIME_EXTERNAL_EMBEDDING_EXPECTED_RESPONSE_MODEL` 绑定该准确标识，三端结构验证通过；不做隐式别名归一化。服务声明的路径不是不可变权重摘要。

语义提取诊断消费者为 `scripts/verify_semantic_extraction.py`，仅接受已冻结合成source bundle，保留完整响应及失败，拒绝覆盖已消费输出。首个公开工程诊断失败：literal原文引用包含前缀但值不包含、harness被解释为execution、配置引用被额外转义。没有修补模型答案或将连通性当正确提案。

首次适配层验收时尚未接通产品完整链。随后上述语义/人类确认/锁定本地目标Run/新评测发布切片已在R03有界通过。现有正式Runtime版本约束要求原子模型版本契约；三个上游接口尚未验证提供该契约，不能把可变远端服务冒充旧本地锁定目标模型。远端RAG索引需要独立模型/维数绑定，不能混用旧ONNX索引或旧质量报告。

显式V2后的新独立S04已执行一次：四字段原值和literal引用全部正确，但部分字段被模型判为data，触发保守澄清，未形成完整预览；原输入/判据/模型响应未改。此结果不是主线通过。完整有界结论见 `docs/status/semantic-remote-validation-20261110.md`。
