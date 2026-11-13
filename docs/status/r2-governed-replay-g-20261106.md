# G独立安全审查：交互与合成写质量重放

本角色仅新增独立测试与报告，未修改业务实现。范围为实际HTTP接口、签名合成身份、真实质量表/Run事件/审批/broker/租约；工具效果仍是本地合成，不算真实业务或产品UI验收。

最终17项通过、1项既有Starlette弃用warning，22.43秒；Ruff、严格UTF8/NUL/AST及diff检查通过。

## 发现与修复

独立发现：`quality_access.resolve`原先核对了Run表、父子绑定和执行摘要，但遗漏第一条RunCreated事件中的主体身份。将已获新审批的质量子Run第一事件subject改为`human:other`后，GET events仍返回200。初次原失败保存在`g-created-identity-initial.log`，测试`test_created_identity_corruption_blocks_reads_and_freshly_approved_execution`保留原断言。

父已补RunCreated主体、Agent ID/版本、模型别名与当前Run/候选的精确绑定。原测试修后同时验证读取与显式continue被拒，合成效果计数保持仅原来源一次。未把原测试未执行到的后续写步骤误称已观测漏洞。

父另行补充的候选删除quality optin不能回退普通resume、候选退役或撤销0%白名单禁止继续，也纳入本独立负向复验。

## 最终覆盖

- 来源旧批准call/params直接提交给新子Run被拒，源批准不授新执行资格。
- 审批者只能读取受限审批投影，不能查看质量来源摘要/模型文本、不能代发起人继续；发起人不能自批。
- 当前白名单撤销、退役、配置修改/删除optin、marker篡改、原始输入变更、父policy摘要/子绑定变更、源结果改internal、审批人失去当前ACL，均禁止新写效果。
- ordinary resume、input及工作台credential登记不能绕质量工作流。
- 两个并发continue请求只一个200、另一个409；效果总数为原来源一次加新子Run一次。
- 持久化RESUMING后丢响应，重复continue拒绝且报告不可发布，不重投未知执行。
- 新批准在执行前过期，零新写并返回auth-required等待决策。此测试不声称“多轮过期再批”最终质量发布已验证；当前单次审批来源契约的后续出口由父集中验收记录。

最终日志为`docs/evidence/r2-governed-replay-20261106/g-security-final.log`，静态与源码扫描结果见同目录G证据。初始整组fixture未导入依赖fixture导致setup错误，以及测试对不存在binding.policy和非可执行状态HTTP码的错误预期，均保留原日志；修正后不作为产品缺陷或业务通过计数。实际RunCreated身份遗漏单独有原始失败证据。

没有浏览器或后台服务进程，无提交推送；测试会话由现有fixture清理。旧质量链、真实UI与固定候选仍由父集中组合验收，本报告不声称完整R2完成。
