# 对话RAG观察上下文：显式v5增量

Console在 `BUILDER_PLANNING_RAG_CONTEXT=1` 时把已授权session候选读取加入既有并行目录收集，外层协议为builder-planning-context-v2，新增rag_profiles六键观察对象。仅flag1要求RUNTIME_BUILDER_PLANNING_POLICY=builder-typed-patch-v5；非法flag或不匹配政策固定503。默认unset/0仍保持原builder-planning-context-v1且不出现rag_profiles键，完整canonical黄金快照及摘要相同，不调用RAG reader。

新读取仍在原30秒整体wall内，包含前后身份、归属及baseline检查、并行RPC、最终16KiB预算。401/403/404/409等当前身份/来源拒绝不会变成空授权成功；502/503按既有可选目录语义返回严格typed unavailable六键和外层failures。原source reader已复核terminal human、session target、当前文档和完整固定模板；selection_is_authorization始终false。无索引创建、生成问答、保存或执行，神经候选资产核验可能重算embedding。

70项定向测试通过（2.79秒，1既有Starlette warning），Ruff0。包含原上下文/候选/整体wall回归、flagoff精确旧JSON、flag错误及政策不匹配、on真实typed投影、源拒绝与可选不可用、RAG分支整体wall取消；日志 `builder-planning-rag-flag-v2-final-wall.log`。A实际RagObservationContext纯解析互验通过；Runtime v5入口/模型策略仍由A/root另批接入，本步不能声称NL RAG整链已通过。

本次仅改Console上下文及独立测试；正在运行的v4 fresh12 native原Runtime冻源、输入、driver、标签均未更改。
