# B：独立本地生成模型执行

交付 `services/runtime/src/runtime/execution/local_generation.py`，不修改共享runner、草稿API、迁移或质量服务。父agent负责共享接线、当前JWT/ACL前后核验、计量/闸口与正式候选回归。独立模型与合成工具/交互分场景，不声称LLM自主工具规划。

显式配置：`harness: mock`（仅复用平台会话生命周期）、`tools: []`、`local_generation: {policy: locked-local-chat-v1, model_digest: <现有GGUF manifest_digest>}`。进程需 `RUNTIME_LOCAL_GENERATION=1` 与dev环境。此配置可用于私有草稿与正式候选同一路径。模块拒混合synthetic_rag、retrieval、工具、外部模型pin、hooks/skills等未纳入路径。模型固定Qwen2.5-0.5B-Instruct q4、CPU单线程、2048上下文/256输出、temperature0/seed42，不新增下载。

复用已有 `docs/models/rag-generative-model.json` 和模型根 `.local/rag-models/generator`；隔离候选显式设置 `RUNTIME_RAG_GENERATIVE_ROOT=/Users/mahansen/Work/ai-platform/ai-capability-platform/.local/rag-models/generator`。既有manifest会校验逐文件SHA/大小、Darwin arm64以及runtime目录，推理前复制到私有临时目录再校验。独立ChatML完整包含persona和纯文本交替history，无RAG固定提示、无LRU结果缓存；每次调用真实tokenize+inference。实际tokenizer超预算拒绝，不截断；子进程限定离线与干净环境，取消信号杀进程并等待清理。

父接线接口：
- `enabled(agent)`；`validate(agent)`同步返回manifest/None；显式坏配置失败。
- `prompt_parts(agent,messages)`已包含完整ChatML framing，直接交 `metering.measure_local_generation(agent=agent,parts=...)`。
- `evidence(agent,messages)`用于MODEL_REQUEST的模型digest/prompt哈希/fresh_inference/offline说明；不含输入正文。
- `complete(agent,messages)`返回text、实际input/output_tokens、model。父必须在调用前后重新验证当前身份/ACL，后验证通过才发Text/Usage/Done。
- `turn(agent,messages,run_id)`提供标准事件包装；不自行替代父授权/闸口。

验证：`RUNTIME_RAG_REQUIRE_GENERATIVE=1 .venv/bin/python -m pytest services/runtime/tests/test_r2_standalone_local_generation.py -q`，24通过、1既有Starlette弃用告警。覆盖真实权重无文档生成、同输入两次实际进程无cache、真实tokenizer溢出拒绝、缺权重无Echo fallback、取消等待worker清理、禁用/错配置/混合路径/模板注入。Ruff及单文件mypy通过。证据位于 `docs/evidence/r2-governed-draft-20261106/b-local-*.log`。

保留真实能力失败：首轮21通过/1失败，0.5B模型对“一加一等于几？只回答一个汉字。”实际回答“一”。原始失败 `b-local-initial.log` 保留。执行测试改为证明实际模型/真实token/非回显及进程调用，而不把算术正确率当引擎协议。该失败是本地小模型能力限制，不能以冻结错误reference宣称事实正确。产品质量验收必须另选有明确正确expected的代表场景，仍保留unknown/失败门禁；本模块不构建通用事实评判。

未提交推送，不接真实业务/付费/生产，不变更旧RAG/Mock模式，不表示R2整体完成。
