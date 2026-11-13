# 对话选择已有授权RAG文档：Console桥接

A/B冻结可选单query协议，Console reader将原文传Runtime GET /v1/builder/rag/candidate-profiles；未给query完全保持旧最近一份观察行为，成功响应形状和固定profile/ref/pins不改。query为非空白1–2000原文，不trim/normalize；重复query、其他actor/tenant/document_id/catalog覆盖及body拒绝。当前ADMIN、签名human、owned target与RPC后归属检查继续沿原路径，Runtime负责有权目录和最终来源ACL。

Runtime按query最多观察5份授权文档，原样filename字面匹配唯一doc后生成其两mode候选；多文档/同名/嵌套子串歧义409且不任选。Console仅在409、小于等于512bytes且精确JSON {'detail':{'code':'RAG_CANDIDATES_AMBIGUOUS'}}时映本地固定BUILDER_RAG_DOCUMENT_AMBIGUOUS，不透传源message/docid/headers；重复JSON键、额外字段、坏JSON、过大或其他码均沿原generic拒绝。root负责给用户固定中文可操作澄清。该拒绝不变成empty成功或触发planner。

普通无query reader和flagoff目录行为不变。原capabilities.query/工具发现仍有1000字符独立预算；build_context新增仅内部keyword rag_query，启用RAG时由root conversation传完整原message（最多2000）。reader使用该完整原文，其他目录仍用旧1000查询；外部planning-context参数不能注入rag_query。HMAC/native message、schema、观察shape与compiler均未截断/改变。新增服务集成例实际HTTP进入conversation→真实context→reader→mockRuntime，同时观测2000末尾文件名完整送达RAG、planner message保持全部2000、工具query仍前1000；Runtime503后turn.failed，无Agent保存或模型推理。

91项定向通过（2.40秒，1既有Starlette warning），Ruff0，UTF8/NUL clean。包括原候选39/flag20/context11及新query21，涵盖原文转发、角色/target原路径、禁scope覆盖、重复/blank/超长、源401/403/404/歧义拒绝、严格错误白名单阴性、flagoff及完整2k消息链。日志builder-rag-candidate-query-console-2000-final.log，旧72/90阶段日志保留，不累计通过量。

选择边界仍明确：最多目录前5份，零文件名命中或大小写不匹配保留实际最近文档观察、completefalse，不能声称命中指定文件；模型应对未观察选择澄清，不把该行为算已找到所有授权文档。无新建索引、生成问答、保存、自动降级或模型重试；神经候选验证可能重算embedding。未改V6 prompt/schema/compiler/标签；当前C已loaded旧checkpoint进程不能算加载本增量，新能力需root后续新fixture验收。
