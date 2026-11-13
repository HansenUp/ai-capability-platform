# C：合成写来源安全质量证据（2026-11-06）

交付仅新文件：`services/runtime/src/runtime/quality/write_evidence.py` 与 `services/runtime/tests/test_r2_write_quality_evidence.py`；共享质量、API、runner、迁移、夹具由父集成。本模块从不批准、执行、重试工具，不复制原审批，不授发布资格。

## 显式范围与证据

沿既有 `draft_tools:{policy:local-synthetic-write-v1}`，另需精确 `quality_governed:{policy:local-governed-replay-v1}` 与 `RUNTIME_GOVERNED_QUALITY=1`。旧写草稿无质量opt-in返回不支持；仍受原dev/SQLite/签名用户/本地dispatch/公开合成ToolSpec、唯一ticket.close_batch与T-SYNTHETIC-*限制。交互、RAG、本地生成与旧只读质量配置混入均拒绝。

`validate_run(session,agent,principal,events,tenant_id=None,subject=None)` 验证已完成真实Run、完整连续事件、Run创建快照、实际组装描述符及唯一写调用。工具链必须为 requested → require_approval → 异人approved → 新allow决策 → executing → executed → public/ok result；审批参数摘要一致、带时区期限且实际执行时有效。拒绝自批、过期、拒绝、未知、人工reconciled成功、外置结果、taint/隐藏推理、附加来源与非合成结果。

操作必须满足原 `gate.idempotency_key(run_id,call_id,args)`、executed事件幂等键、DB ToolOperation同Run/同call/executed/result_hmac一致。只有已完整落地的新操作可作质量证据，不能把unknown或人为对账当成实际重放成功。

metadata schema=`quality-local-synthetic-write-v1`，policy=`fresh-approved-synthetic-write-quality-v1`；含固定rules摘要、descriptor、input/output/approval摘要，以及可核验的source_run_id/operation_id。不会复制原参数、结果正文、审批人或评论；最终输入/答案由父原有脱敏捕获策略控制。

## 接线API

- `enabled/bounded/binding`：显式profile与当前固定工具描述符。
- `validate_run`：每个原source与回归child都必须独立验证，返回metadata或无profile时None。
- `recheck`：有当前用户时重验真实签名/快照/ACL；服务态只接受持久化权威tenant/subject，保守明确identity或unrestricted ACL，不构造用户JWT/组/角色。策略必须仍为require_approval；该状态只表示可等待新审批，不是执行许可。
- `stable_evidence`：剥除Run/operation/approval摘要等易变标识，保留完整fresh_approval_required政策及工具/输入/输出摘要。只能比较已独立validate过的证据。
- `distinct_replay`：要求stable一致且原/子Run与operation均不同。每个子Run必须经现有第二人员审批API取得自己的批准；父回归挂起/续跑接口负责此流程，本模块不代办。

父E仍需绑定原capture/source hash和当前来源重验；父D需新子Run创建、等待新审批、原子状态及一次续跑派发。来源完成不代表回归可复用旧approval；源审批过期发生在执行之后不会抹除历史有效事实，但不能授权下一次执行。

当前策略校验从metadata.source_run_id重新读取权威唯一tool.requested，复核其Run归属、完成状态、合成namespace及input摘要后传真实arguments给gate，不以空对象代替参数。Run创建绑定仅固定protocol/config_digest/snapshot_digest，历史agent_revision要求正整数但不等于当前管理revision；实际双Run验证将当前revision改9/10仍通过，避免100%发布bookkeeping变化错误抹除执行来源。

## 定向验证

实际HTTP/runner/broker **15通过，1既有Starlette warning**；命令 `.venv/bin/python -m pytest services/runtime/tests/test_r2_write_quality_evidence.py -q`。证据 `docs/evidence/r2-governed-replay-20261106/c-write-final.log`。覆盖原Run审批前零执行、异人API批准后一次、新Run在新批准前无新增执行和无质量资格、新批准后真实第二操作、同Run复用拒绝、审批/参数/风险/operation/结果/taint篡改，以及当前owner/approver撤权、策略deny、operation变unknown和服务重验无JWT。Ruff与模块strict mypy通过。

追加测试时曾出现无效UTF8/NUL尾部，原始二进制诊断保留 `c-append-invalid.bin`；已恢复完整有效前缀并使用apply_patch重加，最终严格UTF8/NUL/AST扫描通过。没有改共享业务文件、默认工具目录、审批策略或提交推送。本交付待父整链UI、独审及固定候选统一验收，不称完整R2完成。
