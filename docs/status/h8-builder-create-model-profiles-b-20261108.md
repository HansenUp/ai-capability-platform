# 四步新建前的真实本地模型模板目录

新增独立Console模块builder_create_model_profiles.py，GET `/builder/create-context/model-profiles` 不要求预先创建Agent或BuilderSession。当前ADMIN与终端签名human校验后读取原Runtime `/v1/builder/model-profiles`，返回前再次核human。Runtime仍通过原已锁定模型目录、资产校验及local_generation.validate产生模板，Console只做固定shape、tenant/human和manifest绑定白名单校验，不另造资产工厂。

响应协议builder-create-model-profiles-v1，包含tenant_id/user_id、available、metadata(model_id/revision/manifest_digest)、最多一个profiles及incompatible_features，complete与selection_is_execution_permission均false。无session/agent/version字段；不接受caller query/body、模型目录或权限声明。缺模型明确availablefalse/profiles[]，源401/403/404/409/503保持拒绝，不降级或自动fallback。只读模板不修改原session模型API，不创建Agent/Session、不保存、不执行、不授予执行权限；token不持久化或输出。

前后identity各5秒、HTTP30秒、整体40秒wall；整体超时固定503，不声称已物理停止Runtime资产校验线程。模板严格限制为local-qwen/mock/public/tools[]与locked-local-chat-v1及当前manifest，列明工具、RAG、Skill、hooks、辅助路径等不兼容范围。选择应用和最终save/preflight/run仍须由已有UI及服务重验，目录本身不是执行授权。

新22项独立ASGI/API加旧session4项共26/26通过（1.23秒，1既有Starlette warning），Ruff0，UTF8/NUL clean。验证无Agent/Session写、真实当前Console ADMIN、签名human前后撤权、tenant/user/token/caller scope拒绝、缺模型、源错误、坏digest/toolmix/私密extra/path/超预算及实际async总wall取消。Runtime为明确MockTransport替身，未触发目标LLM；不能替代AB-07实际四步页面选模板/保存/执行验收。日志builder-create-model-profiles-final.log。

router由root后续挂载，C负责四步UI和通用模型picker扩展，本模块未改共享main或其UI源码。
