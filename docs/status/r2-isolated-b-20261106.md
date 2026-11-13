# R2 B：有界本地只读工具质量证据

已实现独立 runtime/quality/tool_evidence.py 与 test_r2_tool_quality_evidence.py；未修改父拥有的 capture/regression/report/API/runner/SDK/前端。

## 实际缺口
原质量来源同时在Agent工具配置与任意tool.*事件两处拒绝，回归只允许无工具单条纯文本；既有正式broker已经拥有完整请求、闸口、执行前、执行完成、结果事件。本模块复用该证据，不新增工具执行器、不绕过审批，不把echo称作业务工具。

## 可接入契约
- enabled(agent)、bounded(agent)：显式quality_tools:{policy:"local-readonly-tools-v1"}；环境RUNTIME_SYNTHETIC_TOOL_QUALITY=1/dev/SQLite/签名用户/TOOL_DISPATCH=local，仅受信model-free Mock及子类。
- spec_binding(agent, tools)：实际组装的白名单工具须read/public/read-only sandbox，唯一cap.ticket.search/cap.ticket.get；输出完整spec与input schema的规范摘要。父在真实context.assembled中附quality_tools字段，不能capture时追认未记录的旧schema。
- validate_run(session, agent, principal, events)：完整顺序requested→decision→executing→executed→result；最多4调用、每JSON最多16KiB；参数schema及16位broker hash重验，同时保留完整SHA摘要；只接allow/read-only/ok/public无offload、hooks、污点或未知/审批调用。元数据只含policy/spec/schema/input/output摘要和调用顺序，不含正文或随机call/Run ID。
- recheck(agent, principal, evidence)：重验JWT有效期/主体/租户、当前Agent与snapshot、当前本地schema与gate工具资源策略。不重新执行工具，不读取哈希外的旧参数正文；当前策略契约不含参数字段。
- stable_evidence：新Run随机call ID不影响比较，工具顺序、schema/参数/结果任何变化仍不同。

父负责来源Run身份/完成/事件全局连续性、单输入与末轮最终文本校验，以及显式固化/冻结/真实broker子Run回归、报告发布与UI接线。工具分支应继续拒input/approval/error/compaction、隐藏思维和敏感上下文；不能因工具模块通过就绕过这些全局约束。

## 验证
24项通过、1既有Starlette弃用warning（2.58秒）；真实签名JWT与当前策略transport、身份拒绝/策略撤权/红线/未知模式/受信模型路径、schema漂移、参数hash、顺序、未知/不完整/污点/offload/hooks、重复及超量调用、畸形事件均覆盖。Ruff、mypy通过，diff-check通过。首次21通过/1失败仅测试漏列既有workbench无令牌403拒绝码，补全拒绝断言后通过，未降低产品检查。日志b-tool-evidence-final.log、b-tool-evidence-mypy.log。

## 边界
这是现有本地合成ticket只读执行器的真实broker证据，并非外部真实业务/生产catalog或生成模型工具评测。默认LOCAL_TOOLS内部分类不被模块全局放宽；仅父合成fixture将既有ticket工具显式标public。当前工具目录权威为本地LOCAL_TOOLS，gate资源与本地fallback资源属性一致；远程catalog生命周期不在本模块范围，不能以目录回退宣称外部撤权已验。写工具（含ticket.close_batch）、需要审批/输入、Skill/并行、RAG组合与工件外置仍拒绝。附件可以由父另以其独立显式profile接入，不能隐式将资源挂载当附件。

未启动服务、未下载模型、无外部业务调用或commit/push。父集中集成和真实UI/固定候选验收完成前，不将此模块单独标为工具质量完整闭环。


## 服务侧报告重验补充（父/F要求）

新增可空principal签名：recheck(agent, principal, evidence, *, tenant_id=None, subject=None)；validate_run(session, agent, principal, events, *, tenant_id=None, subject=None)。原用户JWT路径保持。服务报告必须从权威持久regression/冻结owner取得tenant_id与human:subject，不接受服务主体或缺失/跨租户范围，函数自身不伪造JWT/Principal或角色、组。

principal=None时前后fresh读取当前Agent/snapshot与ACL：仅不受限或明确owner identity allowlist可用；角色/组依赖但无明确identity grant一律拒绝。gate以无roles、无groups/approval的最小owner资源上下文重验当前只读工具策略；这证明服务侧当前owner ACL及资源政策，不声称当前用户JWT授权。调用方仍负责权威Run/owner绑定和正式报告scope/policy。

RULES中明确两条授权路径及service_owner_acl，完整policy_digest绑定其定义。新增服务路径不改变执行器、不重放工具/参数、不扩大工具名单、分类或本地环境范围。

最终34项通过（3.31秒），含无JWT伪造断言、explicit owner/unrestricted、组/角色拒绝、缺失/跨租户owner与当前策略拒绝；Ruff、mypy、diff-check通过。日志b-tool-evidence-service-final.log。共享质量文件由F唯一修改，B全部文件再次停止修改，可释放槽。
