# E：Agent生成配置与问答来源

已完成本批唯一作者范围：AgentBuilder.vue、rag-agent-flow.ts、RagSources.vue，新增rag-generative-agent-flow.test.mjs。未修改共享知识helper、质量页面或全局状态。

Builder新增“Agent RAG回答方式”显式选择本地生成，选择时固定预训练hybrid和神经rerank，读取当前签名human身份及生成模型可用性。知识页rag_generation_digest只是提示，点击核验仍读取当前文档、索引、模型；点击应用再重读模型hash，保存继续已有后端授权核验。异步请求均绑定sequence与文档/模式/回答方式/modelhash选择签名，切换身份、token或路由清除目录及模型，旧响应不能绑定新选择。读取/绑定只读，不引入未知写重派。

RagReference显式generation={model_digest}；非法/null/多字段、缺神经模型、非hybrid或未rerank拒绝，不降级。旧模式无generation时保持旧契约。v4来源保留原实际检索阶段和双模型manifest，新增生成model/prompt/answer摘要、实际token、结束原因及合法citation_refs；生成证据通过D的parseRagGeneration统一校验。来源页面区分摘录/真实生成，显示编号片段、当前生成引用、固定模型及推理参数；无命中显示未调用生成。引用合法、有界数字事实检查不证明语义faithfulness/否定关系/通用事实正确。

验证：新4项生成配置/提示/v4来源/无命中+旧9项helper共13通过，最终Console vue-tsc无错误，所改文件diff whitespace检查通过。证据e-helper.log、e-types.log。本角色未声称真实UI或真实模型推理通过，交由F与父集中执行。第一次types仅父尚在修改quality-chain时遇unknown citations错误；父修复后最终types已通过，未改父文件。

集成提醒：APIcatalog protocol覆盖问题已报告并由父修复。D证据parser当前校验modelhash/id/rev但未独立检查manifest.parameters完整性，真实后端已重验完整lock；G/H可复核畸形响应展示防线。本批不提交、不推送。
