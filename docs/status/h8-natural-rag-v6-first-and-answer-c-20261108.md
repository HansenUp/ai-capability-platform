# V6自然语言RAG首轮与唯一正常回答：仍阻断

本报告不修改V5或V6首次失败工件、场景、测试与旧报告。人工RAG模板已验链不能算作自然语言选择模板成功。

V6完整声明式schema首次被官方pinned b10566 Python converter拒绝：clarify.question的未锚定pattern不受支持。B修复为明确Unicode空白集合的锚定pattern后，实际完整catalog schema离线转换exit0/stderr0；7个root分支、2个RAG ref enum、1个模型enum和字段顺序保留，8个结构witness有效。证据分别为grammar-declarative-v6-first-20261108与grammar-declarative-v6-anchored-full-body-20261108。后者审计脚本曾误以为key在inline，实际是-kv规则拆分；已按实际规则完成静态核对，未改候选。离线grammar可转不等于模型语义通过，更不是抓取C++实际grammar。

最终current-source修复夹具65184中，前置通过实际页面上传新公开TXT、神经索引与无Agent预算probe，只读取得完整body/预期。首轮token预算1004+512<4096；单次真实模型start请求后，服务HTTP200、turn completed，但decision clarify，问句只重复已有filename、neural_generation、人设和x_rag并询问是否确认，而没有询问真正缺失项。严格propose预期失败保留，不标单轮成功。实际模型1003输入/197输出token。

首轮唯一请求f4071974-df05-4631-88b4-7e1ea27e7362，session90cb466670a6582720eaec4f706bfdc416f06ef9b5af8082c6007ea75a30b153；startup1，manualsession/proposal/picker/conversation均0，未确认保存，无Run/质量操作。完整证据natural-rag-v6-first-1794078540014。

随后按父明确授权单独冻结正常答复：“确认按上一轮原需求生成待确认草稿，完整保留指定人设、文档模板与config.x_rag；不要保存、执行、审批或发布。”只读原history/current context，原persona、RAG ref、搜索/生成/NLI pins、x_rag与完整四字段预期均不变；历史原user与真实assistant问句逐字保留，baselineNone。新body预算1178+512<4096。

这一独立多轮场景只提交一次新conversation请求97d8d470-7f92-4d6f-83b1-9ba2969e958a，startup0/manualsession0/proposal0/picker0。模型仍completed/clarify，问句与首轮逐字相同；实际1177输入/197输出token。actual planner_input与冻结第二body逐JSON对象一致，不是body漂移或自动重采样。第二strict预期亦失败，未进一步保存、执行、固化、回归或灰度。完整证据natural-rag-v6-answer-first-1794079359012，准备证据v6-continuation-budget-1794078800。

两模型作业94513、10600均terminal exit1，没有第三回答或重复POST；此固定V6自然语言RAG多轮主线仍阻断。原生声明式grammar、短投影及token可容纳输入，并不能代替实际用户意图和可行动澄清正确性。后续策略由父独立冻结与验收，不能回改这两次失败为通过。
