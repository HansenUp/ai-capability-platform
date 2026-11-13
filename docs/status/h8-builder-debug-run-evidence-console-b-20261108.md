# 同会话读取原Run RAG来源证据

在既有builder_debug.py新增GET `/builder/sessions/{sid}/debug/attempts/{attempt_id}/run-evidence`，不改shared draft_debug_proxy，不接caller Run ID或query。复用checked、debug.binding/proxy，前后都核当前ADMIN/tenant/human/session归属及原attempt source。响应采用原isolated-draft-run-evidence-v1，额外附Console session_id/tenant_id/user_id便于UI拒绝迟到错scope。

严格匹配原inspect的attempt/debug/source agent+version/snapshot digest与实际result.run_id，含result.snapshot_digest自洽。只读原Runtime持久rag.retrieved事件，保留原seq/type/payload/ts，文档id/version/sha与原historical rag_reference相等。不是用当前草稿替换历史pin；不会创建Run、造事件、执行模型或自行ACK。

10条与128KiB上限同时核Runtime输入及Console最终scope投影，不切片单个payload。拒绝非rag事件、无序/布尔seq、跨源pin及嵌套prompt/messages/authorization/token/secret类字段；额外top-level model_prompt不转给UI。complete=false保留为显式不完整或非终态，不能当质量通过。来源401/403/404等原拒绝不返回缓存片段，末尾权限失效同样403。

新专项27项加既有Builder debug6项共33/33通过（1.53秒），Ruff及UTF8/NUL检查通过，1既有Starlette warning。真实Console app/DB，Runtime为明确只读transport替身，非实际Run/生成证明。覆盖scope、人/租户/role/token、原Run全部绑定键、bounds/source/private fields、来源拒绝、迟到撤权、禁止client runid和incomplete语义；另验证来源403后原inspect仍只给元数据且可显式ACK，不会/execute。日志docs/evidence/h8-mainline-20261107/builder-debug-run-evidence-console-final.log。

Runtime原Run来源API由A负责，来源按钮及真实两模式页面链由C/父统一验收。本次无文档创建、模型推理或真实账本操作；先前31项检查点不累计为新增33项之外的覆盖。
