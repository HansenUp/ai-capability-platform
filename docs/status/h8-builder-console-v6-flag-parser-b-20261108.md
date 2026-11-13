# Console V6 开关与拒绝证据接线

BUILDER_PLANNING_RAG_CONTEXT=1现在明确允许builder-typed-patch-v5或builder-declarative-intent-v6，其他政策仍固定503。flag unset/0仍输出原v1目录且不多rag键，旧canonical黄金快照继续通过。启用时仍为v2观察目录、原30秒整体wall及源拒绝/optional unavailable边界。

失败诊断strict parser允许已审v5与新v6政策字符串，其余协议、字段集合、tenant/human/session/input_digest/code绑定、failed/unavailable/confirmablefalse/executesfalse均不变。新测试确认v6/v5错input_digest或多model_intent字段仍整块丢弃；不会从hash诊断创建提案或采用执行结果。按root后续精确合同允许BUILDER_INFERENCE_TIMEOUT/CANCELLED，且两者failure_stage必须inference；只读真实固定code、不据message或耗时推断。Runtime低层映射和固定中文reason归root/A，未猜测旧75022实际失败原因，未透传message/raw。

初81项通过，补两固定inference码及stage/code mismatch/raw-extra拒绝后最终83项定向通过，Ruff0，1既有Starlette warning。包含flagoff黄金、两种允许政策各源状态、原上下文与原strict rejection测试。最终日志builder-console-v6-flag-explicit-codes-stage-final.log，首日志保留。声明式Runtime模块/测试hash仍为5ed750a6…/160ac01c…，短prompt未改、无native。本步不代表v6模型或真实NL RAG准入。

## 后续显式V7兼容增量

root审核独立V7提示候选后，仅将RAG flag允许政策和strict rejection policy有限白名单增加builder-declarative-intent-v7；其余形状、绑定、失败不授行动、flagoff旧输入及query语义不变。81项本次专用兼容测试通过（1.66秒，只含flag/parser两组，与上文历史组合不累计），含v5/v6/v7各拒绝状态、v7正确诊断及错摘要/extra整弃、未授权v8拒绝、flagoff黄金；Ruff0。日志builder-console-v7-policy-compat-final.log。

当前context源7e099565…、rejection parser ce914d07…；query reader仍9979a908…，V7提示模块仍96b66dc4…未改。无descriptor扩展、Runtime策略接线或native；不改变V6首次真实clarify的原严格失败事实。
