# R2 C：有界合成TXT附件质量证据

已实现服务与定向验证；共享固化/冻结/回归/报告/发布接线及最终产品整链由父统一，不以本模块通过冒充整链完成。

实际缺口：现有上传把合成TXT正文保存在`ContinuationInput.composed`，实际作为用户输入交给runner；不是artifact引用，`run.created.attachments`也不标识这种路径。原质量链可能仅把该JSON当普通文本，未绑定上传登记、文件正文和当前会话权限。

新增`runtime/quality/attachment_evidence.py`：

- `capture(session, run, principal, messages) -> dict | None`：单用户输入、本人同租户已完成Run，回读真实ContinuationInput、WorkbenchAttempt、Conversation、RunInput和首事件；核对上传scanner、登记fingerprint/HMAC/snapshot、配置/来源摘要、输入hash。伪造协议JSON无登记拒绝。
- `recheck(session, principal, evidence, input_text) -> None`：每次固化/冻结/回归/报告重验原始来源与当前授权；source Run/Agent/会话/登记变化或撤权拒绝。
- `replay_input(case) -> str`：校验冻结证据并返回含真实TXT正文的原始输入；不能只用文件名/摘要代替执行内容。必须配合`recheck`，该函数本身不授权。

证据schema为`quality-synthetic-attachments-v1`，包含scanner、原Run/登记/会话ID、输入/问题hash、文件名/bytes/hash、证据摘要；不另复制正文。原始正文仅随用户显式确认的冻结input保存。question/filename/text分别通过现有public-text clean且必须保持不变；需要PII脱敏或检测到secret时拒绝，避免改写导致不可重放。支持≤3个UTF8 TXT，每个≤4096bytes，总输入≤16000字符；拒绝重复文件名、历史选择、错误scanner、坏摘要、路径文件名和非public分类。不是通用DLP、病毒扫描或语义正确性评分，不支持artifact图片、PDF/OCR或生产文件平台。

父接线：preview展示attachment_evidence并保留模块验证后的原输入；confirm将证据存source_binding；datasets将证据存frozen case；start/evidence/report/reuse在真实执行或读回前后调用recheck，实际子Run使用replay_input返回的真实内容。仍沿用现有父级Agent、模型/工具、安全、输入与质量闸门，不放宽通用工具执行。

验证：新增19项真实HTTP上传登记/执行后的服务测试、既有8项附件扫描/上传测试，最终组合27/27通过（8.82秒，1条既有Starlette弃用warning）；Ruff、mypy通过。覆盖原文重放、无正文metadata、主体/租户/原Run删除、登记/输入hash/候选篡改、会话所有者变化、Agent撤权、PII/secret/超限/错误scanner/历史/伪JSON等。日志`docs/evidence/r2-isolated-quality-20261106/c-attachment-{final,ruff,mypy}.log`。

仅新增该模块与`test_r2_attachment_quality.py`，未改共享入口、迁移、SDK、前端或他人文件；无commit/push，无自有长期服务或额外模型。文件已停止修改，可供父集成。

## 服务端发布摘要重验补充

新增`recheck_service(session, evidence, input_text, tenant_id, subject)`，五个位置参数供已认证服务端报告构建调用；tenant/subject必须来自持久回归，不得取客户端声明。此入口不构造Principal、JWT或角色/组声明，不调用用户capture冒充用户。直接读取并核对原Run/ContinuationInput/Conversation/WorkbenchAttempt、精确owner/tenant/current scope、登记fingerprint、首创建事件、原input hash、当前来源Agent public分类及snapshot。当前Agent ACL仅显式owner身份或unrestricted可在无用户声明下证明；只依赖角色/分组或owner已撤回时拒绝。仍不产生新的发布资格。

增加16项服务侧测试，含禁止构造Principal/调用capture、owner/tenant/scope/原会话/登记/首事件/input/候选篡改，以及unrestricted/完整或短身份allowlist、角色/组依赖和撤权。最终新增35项+原上传8项组合 **43/43通过（14.98秒，1条既有Starlette弃用warning）**，Ruff/mypy通过。最终日志`c-attachment-service-final.log`、`c-attachment-service-mypy.log`；初始27项证据保持。

实现服务helper时第一次shell追加区出现非UTF8/NUL字节，原模块10561字节前缀完整。异常完整文件保留为本批`c-attachment-append-invalid-utf8.bin`；F同时保留首次collection失败日志。已恢复完整原前缀并改用apply_patch添加helper，随后严格UTF8/NUL扫描、Python compile、Ruff、mypy和43项组合全部通过。此记录属于写入异常及恢复，不归因并发、任何作者或产品逻辑；不把损坏中间件当有效候选。

服务接口和全部C源文件再次停止修改，供父/F统一集成与固定候选验收。
