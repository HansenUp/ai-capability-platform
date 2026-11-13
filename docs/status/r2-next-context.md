# R2下一小批：真实上下文计量契约（2026-11-05）

## 交付与原型映射

对应 `console.agents.06`（预算）、`console.builder.03`（真实占用）、`console.debug.03–04`（分区/统计）的最小后端支撑。不是39项完整页面验收，也不是完整执行约束④。主agent负责页面接线与共享入口；本任务新增 `context/metering.py`，为 `assembler.Assembled` 增加兼容的精确 `system_parts`，并修正旧媒体计量断言。没有改SDK/数据库/runner共享入口。

## 固定契约

`measure_request(agent, system_prompt, messages, tools, skills, harness_name, loop_owner, system_parts=None)` 使用即将传入 `harness.run_turn` 的真实参数。以关键字参数调用。返回 `RequestMeter`；`.payload()` 只包含摘要、完整性、分区计量、来源和未知原因，无提示词、Skill正文、工具Schema、检索结果或磁盘路径。

- schema：`actual-request-context-v1`。
- 分区：system、skills、tools、retrieval、history、memory、framing。
- LiteLLM复用其真实 `to_openai_messages/to_openai_tools` 转换；包含完整工具描述/参数Schema、转义后的参数、历史、推理回传；不计能力配置字节或工具数量。
- 估算器为 `serialized-unicode-ceil-div3-v1`：实际逻辑输入JSON字符数除3向上取整，明确 `estimated`，不是模型分词器实测或计费Token；分区独立取整，不能假定各分区Token和严格等于总估算。字符数仅是来源信息。
- assembler按实际拼接拆出 system/Skill内联或渐进描述；外置资源由主agent追加精确retrieval块，要求各system_parts连接后与实际system逐字相同，禁止重复计Skill或资源。
- `load_skill/read_skill_file` 真正返回的正文、`knowledge.search/data.query` 真正回灌的结果按前序权威工具调用归入对应分区。仅Skill目录引用不等于已送正文，不按名称长度计Skill Token。外置artifact仅在引用实际送出时计引用，正文经read_artifact回灌才进入实际历史。
- 媒体、原生/内部不可见的SDK/stdio/harness上下文标 `unknown`、完整Token为null，不使用固定1500冒充媒体成本；保留已见文本估算。未知不是零。
- Mock明确 `synthetic-mock-adapter-input`；不冒充真实厂商请求。未知原生适配器为 `platform-visible-input-only`。
- request_sha256绑定实际逻辑输入、Agent/版本、模型别名与Harness。stable_prefix_hash绑定实际完整system与工具Schema，排除变化history；只证明观测到的前缀稳定，不证明厂商缓存命中。
- `truncated:[]`、`input_mutated:false` 保留兼容字段并明确计量不会静默裁剪实际输入。

`config_of(agent.config)` 校验可选 `context_metering`，`enforce(config, meter)` 在每次主模型调用前执行：

```json
{"context_metering":{"max_input_tokens":10000,"limits":{"tools":2500,"retrieval":3000},"require_complete":true}}
```

上限均是1..2000000整数，拒绝bool、未知字段及非整数，不能失效后回退无限制。无配置保留旧执行行为但仍记录真实来源。存在任意预算或require_complete时，输入未知即 `CONTEXT_METERING_UNAVAILABLE`；估算超限为 `CONTEXT_INPUT_BUDGET_EXCEEDED`；非法配置为 `CONTEXT_METERING_CONFIG_INVALID`。失败进入真实Run failed，不能调用模型。阈值是明确估算政策，不能承诺厂商精确硬Token上限。

## 辅助模型请求边界

LLM压缩发生在主MODEL_REQUEST之前，thinking_summary Hook也可能另调模型，不能声称主请求计量已覆盖它们。本批选择小而明确的受限契约：有context约束的profile拒绝 `context.compaction=llm` 及现有BUILTINS声明 `calls_model(params)=true` 的Hook，纯truncate/off仍可用。发布与drive入口必须先调用config_of，发生在任何compaction或模型请求前。无约束旧profile保留这些辅助模型行为，其请求不属于本计量schema覆盖，后续需在实际模型出口统一计量后再开放受限profile。

## 集成与验收

主agent已将初始CONTEXT_ASSEMBLED改为真实meter payload，保留assembled工具/Skill元信息；每轮压缩后、真正调用前重测最终history+动态工具+资源注入，MODEL_REQUEST.context_metering存证并enforce。入口先校验受限profile，避免辅助模型先行绕过预算。

定向命令：

`.venv/bin/python -m pytest services/runtime/tests/test_r2_context_metering.py services/runtime/tests/test_s6_integration.py::test_context_assembled_reports_image_tokens services/runtime/tests/test_s9_compaction.py -q`

结果 **41 passed / 1既有Starlette弃用warning**，其中自有33项、修正媒体1项、已有压缩7项。包含：

- 用真实LiteLLMHarness+HTTP替身捕获最终请求，核对完整system、合并工具调用、Schema、reasoning与中文实际输入的序列化计量；不调用付费模型。
- 相同工具数但Schema增长会增加计量；配置中的巨大无关元信息不会冒充输入；精确Skill/retrieval分区不重复。
- 真实runner超限零run_turn、未知原生上下文预算拒绝、合格预算只执行一次并写MODEL_REQUEST对应meter。
- LLM compaction预算profile使用足以触发压缩的旧历史，辅助摘要spy为零调用；LLM thinking_summary声明也在执行前被拒绝。
- 原媒体保护不删除：实际image_url字节投递、初始消息指纹、事件不含base64均保留/加强，计量明确unknown/null。
- 旧压缩“不截断真实history”与truncated兼容断言全部通过。

两生产模块mypy通过，4目标Python文件Ruff/格式及定向diff检查通过。定向证据见 `docs/evidence/r2-next-context-20261105/`；组合回归、浏览器和最终源码摘要由主agent集中执行，不能将专项数重复累计。

## 共享工件盘点与下一步最小恢复契约（尚未实现）

现有 `context.budget.offload_if_large` 将大结果写入 `WORKSPACE_DIR/<run>/<artifact-id>.txt`，TOOL_RESULT保存引用，read_artifact只查本Run本地目录；附件跨Run按当前主体/租户和历史Run查找后复制。图片带SHA256并在投递前验证；大文本外置没有等价的持久对象完整性元数据。Redis事件/租约接管不会自动复制本地工件目录。因此当前是**本地工作区模式**，共享磁盘不可用时，不具备异节点按原引用恢复的承诺。既有3.485秒接管证据不能替代该场景。

共享工件模式未来应先固定而非默认启用：

1. 对象key由可信服务按tenant/run/artifact生成，引用不暴露任意路径；读取重新验证Run授权和租户，不凭ID持有即授权。
2. 不可变记录绑定媒体类型、长度、SHA256、data_class、创建者与原Run；先原子落对象，校验后再持久引用。事件成功但对象缺失/损坏返回明确ARTIFACT_UNAVAILABLE/INTEGRITY_FAILED，不回退到同名本地文件、不造空结果、不重执行原写工具。
3. 存取后端协议必须覆盖put-if-absent/get/delete与超时/未知结果；签名临时URL不能进长期事件。生命周期跟随Run/租户保留政策，未定政策不自动删；孤儿对象清理另有可审计流程。
4. 用本机共享目录/对象存储替身和两个不同本地工作区验证：大结果外置→原持租约节点退出或目录不可读→另一节点接管→相同旧引用读取相同摘要/字节；同时覆盖跨租户、摘要篡改、对象不可达和保留删除。

本次未改变工件存储实现、未运行这条尚缺的异节点大工件恢复测试，不宣称共享恢复已经完成。它是支撑恢复可靠性的前置契约，不等于完整R8建设。

## 剩余差异

模型专用tokenizer/厂商媒体计量、原生隐藏上下文的实际出口观测、完整分区预算UI及并发/输出Schema④仍待后续。当前实际请求估算和服务端拒绝机制已可用，但不能将原型实时“配置占用”显示为最终调用计量，也不能把配置预估装成实测。
