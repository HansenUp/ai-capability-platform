# v5自然语言RAG产品验收：冻结场景与前置

此链与已通过的人工RAG模板链分开。冻结场景evals/builder_natural_rag_product_scenario_20261108.json：公开设备保修TXT，用户通过自然语言指定实际filename、neural_generation模板和逐字人设，config.x_rag要求audience字符串、retain布尔、limit数字逐类型保留。预期完整四字段为固定persona/default-chat/mock/public/tools[]/真实服务候选的完整synthetic_rag引用+上述扩展；不能由模型实际draft反推或放宽。

模型必须原生输出apply_rag_profile及真实observed profile_ref。ref独立核完整factory profile canonicalSHA，输入外协议builder-planning-context-v2，RAG观察内协议builder-rag-planning-context-v1。实际模型证据必须signed Console scope、原body/capabilities摘要、部署schema/manifest/policy、native sampling/fresh inference/no repair、atomic-typed-patch-v5。原子展开服务已验证候选是结构化编译，不是修复错误模型输出。目标Agent禁止手动session/proposal/picker捷径。

prelude在58410实际页面上传并建神经索引，再通过页面建立独立budget-probe会话；该会话未创建Agent，不是NLP目标。signed GET真实planning-context产生完整PlanInput，只有上传、建索引和预算会话三个前置POST，无规划、执行或质量请求。1/1通过8.30秒，证据v5-budget-1794075300/prelude.json、plan-input.json、expected-four-fields.json。源metadata UI pins、固定生成/NLI模型清单、候选hash及场景SHA均在首次推理前验证。

父使用锁定14B tokenizer检查该完整实际body：3327输入+512输出预留=3839<4096，无截断、未做LLM推理；部署锁见同目录deployment-freeze.json。首次真正native完整链仅在父明确grant后由h8-builder-natural-rag-mainline-live.test.mjs启动，batch natural-rag-v5-first-1794076105665（句柄75022）；不重上传或重建同源索引，未自动重试。

后续出口：正确原生选择→人工确认server pending→同会话实际RAG Run一次/刷新同attempt/持久原来源→ACK→明确脱敏与capture→冻结新数据集→人类0%白名单候选→当前兼容性/新回归/真实逐条NLI报告，只有实际达标才再人工10→0。模型选择错误、源失权、unknown或质量blocked均保留真实状态，不换UUID/不改标签、不静默关键词回退。本文件此刻只记录冻结/前置及首次作业开始，不将其写作已经走通；终态另补真实回执。

## 首次真实native终态（未通过）

75022已terminal exit1。唯一startup HTTP200，但state/turn.state=failed，decision unavailable，failure_code BUILDER_PLAN_UNAVAILABLE；本次约188秒（18:28:33.539Z请求，18:31:41.539Z终态）。request e384ed7c-c33c-42c7-90b3-2284b90800c6，session d9f8e12c7f1bb4ad5d9e56983ce3a3418847fb7daad04e2b020c85237aca4f81，turn b4d8b89125154b1eab02db7c51efa05a。无可确认提案（pending_action_id=null），没有人类确认、Run或质量写；浏览器唯一POST=start，manualsession/proposal/picker/conversation均0。没有自动重试、换预期或人工补提案。

failed turn中实际持久planner_input与预算用冻结plan-input.json逐JSON对象完全一致，排除了本次body漂移。耗时与180秒引擎预算接近，但不能只据耗时决定根因，需父核对应Runtime原始诊断。当前不能把人工RAG链成功或预算可容纳输入写成自然语言RAG已通过，也不能由本次unavailable判断未观察到的语义选择正确性。

证据目录natural-rag-v5-first-1794076105665保留原planning-receipt、完整最终请求计数/错误、截图；总日志c-natural-rag-v5-first-1794076105665.log。首次场景、标签、原source索引和完整四字段预期保持，后续只能在独立诊断与明确新grant下评估，不改写这次失败。
