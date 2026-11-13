# 同会话RAG目录与配置模板桥接

新增 `services/console-api/src/console_api/builder_rag_profiles.py`，父已接main。GET `/builder/sessions/{sid}/rag-profiles/documents?limit=1..5` 返回当前用户有权读取且已索引合成TXT的白名单元数据；POST `/builder/sessions/{sid}/rag-profiles` 只读请求 `{document_id,version:'1',sha256,mode:'keyword'|'neural_generation'}` 返回模板。客户端不可传config、tenant、agent或version目标覆盖。

返回protocol分别为builder-session-rag-documents-v1与builder-session-rag-profile-v1，携当前session/tenant/user/agent/version、available=true、complete=false、selection_is_authorization=false。每次当前ADMIN、终端签名human及session归属核验，源返回前再次核会话归属。只转发当前human token，不传管理员服务凭据。

Runtime源401/403/404/409/503保持拒绝，不包装为空目录成功；503明确available=false，神经模式不偷偷切keyword。目录限制5条、16KiB，过滤原文和路径等非白名单字段。模板核当前文档UUID/version/sha、mode/profile固定字段与public/tools[]，神经模板核hybrid/rerank和严格pin结构。再复用既有rag_mounts.validate_config→Runtime /v1/rag/validate进行完整RagConfig及当前human文档/index/model pin授权校验，没有另复制授权或资产校验状态机。

新增专项API测试27/27通过（1.42秒），Ruff通过，唯一warning为既有Starlette BlockingPortal弃用。测试使用真实Console app/DB，Runtime HTTP仅为明确标注的transport替身，不能称实际模型或索引验收。覆盖两模式、未保存target不创建Agent/不改session、各源拒绝不fallback、human/tenant/role/token隔离、oversize/超条数/坏pin/配置混搭/未知字段、额外target参数，以及第二次RAG权威校验撤权/模型不可用仍拒绝。允许的Runtime调用仅目录GET、只读profile POST、原validate POST，无生成问答、无业务写。真实neural verify_index可能实际做embedding重算以校验索引，不能称整个工厂零任何推理。

日志：docs/evidence/h8-mainline-20261107/builder-rag-profiles-console-first.log。Runtime目录与工厂由A负责，UI由C负责，父统一新夹具和最终真实页面验收；本增量未修改规划策略/schema或模型准入结论，未启动新夹具或实际推理。

预算对齐增量：仅本模块新RAG source RPC与后续原validate RPC等待各75秒，覆盖Runtime工厂60秒检查预算。父给共享rag_mounts.validate_config增加可选timeout参数，其他调用默认5秒不变；本模块显式传75。新增constructor观测测试验证真实两个AsyncClient均收到75，而不是仅更改常量或mock最终结果。最终28/28通过（1.49秒）、Ruff通过、1既有warning；日志builder-rag-profiles-console-timeout-final.log。延长等待不等于性能达标，也不代表超时后后台线程已取消；无生成问答/无业务写的限定不变。
