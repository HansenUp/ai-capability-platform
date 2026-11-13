# A：草稿真实隔离执行服务（2026-11-06）

已实现新 `runtime/draft_execution.py`，旧 Mock 草稿协议未改。本服务不新增或发布 AgentVersion；从 Console 已签名的 DebugAttempt 不可变快照构造脱离 Session 的执行对象，以现有 runner、授权、工具闸门、预算、并发、来源和 Run 事件账本实际执行。

接口：`agent_from_attempt(row)`、`validate_local(agent, principal)`、`execute(row, principal)`、`load_for_run(run, principal)`。父入口负责签名、PREPARED→EXECUTING CAS和外层回执状态。execute 在一次事务内持久 Run、RunInput、DebugAttempt.result.run_id 后才驱动一次；既有 run_id 无条件拒绝重投。rollout 为 `isolated-draft:<attempt_id>`，非 durable，不入正式发布流量。父异常、reconcile、acknowledge不得丢弃已绑定 run_id。

load_for_run 仅对非隔离 Run 返回 None。隔离 Run 的当前本人/租户、尝试快照摘要、RunCreated 来源绑定、Agent/版本、run_id 和 execution_mode 必须完全一致；rollout被篡改时反向查询尝试绑定并拒绝，不能回退同名正式版本。读取时重验签名身份、当前 Agent ACL、RAG 文档/模型授权。父普通 resume 对隔离 Run 显式拒绝，不将它重新驱动；取消沿用既有接口。

边界：显式 `RUNTIME_DRAFT_REAL=1`、dev/SQLite/签名用户、本地 Mock adapter及现有显式本地 RAG 路径。纯文本 Mock 不冒称生成模型；配置本地RAG时实际执行既有检索/生成。只读工具限定 echo、ticket.search、ticket.get；写工具、Skills、hooks、discovery、summaries、user_input等拒绝。工具结果仍按当前配置如实区分进程内开发执行器与本地能力网关，不声称真实业务。附件由C及父接线，本服务本批仅单条文本输入。

验证：新增17项通过，1条既有Starlette弃用warning，4.38秒。包含真正driver完成、无AgentVersion/发布写入、只读工具经过正式闸门、防重投、快照/Run绑定篡改、跨主体拒绝、Agent撤权、profile/无效令牌、实际未发布keyword RAG检索及文档撤权。mypy单生产模块、Ruff、diff-check通过。日志位于 docs/evidence/r2-isolated-quality-20261106/a-real-draft-tests-final.log、a-real-draft-mypy.log。未使用HTTP/数据库种子来冒称产品页面整链；新UI/质量接线及统一验收由父/后续角色完成。

仅修改新服务、新专属测试及本报告，无共享runner/state/迁移/API/SDK/前端修改，无commit/push，无自有后台服务。
