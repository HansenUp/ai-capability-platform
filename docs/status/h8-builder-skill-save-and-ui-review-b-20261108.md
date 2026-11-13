# Builder Skill配置保存增量与独审

新增builder_skill_save.validate_change由父接在Builder确认事务写入之前；仅新增/变更且最终非空的skills重新核验。当前人令牌、ADMIN、owned目标、完整基线、session revision/pending前后绑定；逐项listed manifest、当下依赖策略和proposed tools/discovery scope参与Gateway resolve，要求完整锁匹配并重读manifest。整段30秒、单RPC10秒，401/403保留，其余失败关闭。不写DB、不提交、不赋予权限。

原样继承的旧opaque引用保留，新改引用只允许name/version；空列表/None移除保持旧语义。新增技能与存在的RAG或local_generation键拒绝，即使值为空。不变引用不新增远程检查。

验证25项通过（1.22秒，1条既有Starlette弃用warning），Ruff零。包含当前目标真实DB归属/基线/修订变化、跨人404、上游401/403/409、锁/manifest变化、依赖拒绝、超时、opaque保留及不突变。首次17项通过；第二轮追加工具写坏UTF8/NUL导致收集失败，日志保留，最终源已确认UTF8无NUL。

只读审查C的BuilderSkills/helper及父接线：身份/目标/config scope和sequence防迟到响应，令牌发送即清空，目录与实际readiness摘要绑定；仅只读免审批项可选，已有同名不同版本拒绝；深拷贝旧引用，输出仅显式merge skills，不替换其余配置。准备操作只填composer，发送/确认仍用户动作；父pending/unknown/dirty/busy锁保留。未发现可达新增阻断。

范围仅已保存target的真实目录选择与配置保存。Runtime发布才冻结Skill锁；现有local_real draft路径明确不支持Skill，故不能声称Skill执行/质量/发布完成。合成签包fixture并非业务治理上架或评测通过。旧模型NO_GO与checkpoint8均不变，新真实UI结果等待父/C独立验收。
