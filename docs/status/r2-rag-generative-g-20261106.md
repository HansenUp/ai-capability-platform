# G：生成式RAG独立安全核对

本角色只读审查生产实现，独占独立安全测试和本报告。故障数据仅临时模型副本或私有测试数据库，不修改保留模型，不把API/SQL测试当产品UI闭环。

编写13项检查：实际模型暖cache后缺安装；GGUF/生成CLI/tokenizer同大小篡改三分支；malformed锁和无路径泄漏catalog；非法配置和撤权在推理前拒绝；实际prompt检索分区预算拒绝发生在生成前；实际模型生成期间撤权后runner不持久/交付答案；质量链在实际生成后复核当前授权；实际生成后注入非法引用或仅引用无正文不降级摘录；搜索接口实际生成后撤权不返回答案；旧Run内容与发布校验缺generator拒绝。

独审发现质量expected原实现await生成后没有新session复验授权，存在生成期间撤权race，已向父agent报告，父agent补当前JWT/expiry、当前ACL、索引/模型二次验证。另生成来源前端parser原未检查manifest.parameters，已报告父agent并由父统一修复，复用完整锁参catalog契约。

Ruff通过；A完成真实推理后，首次集成11通过/2测试断言错误已修（AgentVersion使用id主键、旧Run拒读按既有策略404隐匿），未因此修改产品。最终strict真实13/13通过、0 skip、1已知Starlette warning，57.33秒，证据docs/evidence/r2-rag-generative-20261106/g-security-final.log。实际GGUF/CLI/tokenizer副本故障均finally清理，保留原模型未修改。取消kill/reap与真实tokenizer完整上下文拒绝专项由A负责，本角色避免重复计数。质量规则是有界数字事实/引用，不是通用事实、关系或否定理解。

最初在A尚修复CLI兼容及更新锁时启动的旧进程4失败/7setup错误保留g-security-initial.log，不作为最终模型结论；修复测试断言前的11通过/2失败保留g-security-integration-first.log。最终通过依赖父当前源码的生成后重新验权和仅引用无正文拒绝，未把旧日志覆盖成通过。
