# 隔离调试真实Run来源证据出口

新增 `GET /v1/draft-debug/attempts/{attempt_id}/run-evidence`，只在既有draft_debug router中增加只读段。
不改runner、DebugEvent或EventLog写入，不补造rag事件。原prepare/execute/inspect/ACK流程不变。

`isolated-draft-run-evidence-v1`返回attempt/debug/source-agent/version/snapshot/run绑定、run_state、
从原owned快照派生的完整`rag_reference`、原始`rag.retrieved`事件seq/type/payload/ts，以及`complete`。
不从后来修改的当前草稿解释历史来源；不接受caller Run选择或任何query。

复用enabled/owned与real_content_available（内部load_for_run），精确验证真实local_real绑定、
Run tenant/human/source版本及created.rollout必须为当前attempt；读取后再次当前源ACL重验。
只返回该Run的rag.retrieved白名单，不返回run.created、工具日志或原模型prompt。
事件的document_id/version/sha必须匹配原snapshot的固定RAG引用，疑似私密prompt/token字段拒绝。
源失权403无内容，但原inspect元数据/ACK清理继续可用；mock_only或未有真实Run返回409，不伪造Run。

最多10条、总响应128KiB；多余或过大的事件不切片、不重写payload，`complete=false`。
非终态亦false。直接查询持久事件，不拿可能滞后的Run.last_seq投影静默隐藏额外事件并假称完整。
`complete=true`仅表示这份有界来源事件读取完整，不代表模型答案、质量门禁或NLI语义评测通过。
generation中的实际usage/pins来自原事件；evaluation配置pin不冒称已执行NLI推理。

专项9项通过，连同原draft_debug/isolated HTTP共35通过，1条既有Starlette弃用warning，Ruff F/E9通过。
正例实际用原签名prepare/execute跑model-free关键词RAG，读取items与原EventLog完全相等且GET不增事件。
覆盖当前撤权后403但inspect/ACK仍成功、异人/租户404、query Run注入422、mock409、同owner其他attempt
Run指针篡改409；overflow/oversize/wrong-source/raw-prompt/working用显式合成负例验证边界，非模型能力证据。
Console同会话proxy及RagSources实际展示由B/C/父统一集成验收，不提前宣称UI链通过。
