# C：显式交互草稿生命周期

实现文件：`services/runtime/src/runtime/execution/draft_lifecycle.py`；测试：`services/runtime/tests/test_r2_draft_lifecycle.py`。共享 API、runner 和 UI 接线由父 agent 负责，本角色没有修改这些文件。

当前缺口是旧私有 Run 的 `/resume` 被一律拒绝，普通续跑又从正式 AgentVersion 装载快照，不能安全复用。新模块保留原有 Run 状态机、输入校验、事件重放和执行租约；不建立第二套状态表。

- 显式 `config.draft_lifecycle={policy:local-interactive-draft-v1}`、`user_input=true`、`RUNTIME_DRAFT_INTERACTIVE=1`，仅 dev/SQLite/签名身份/公有合成输入，无 hooks、skills、discovery、summaries、RAG。D 的显式合成写工具 profile 也可走同一续跑机制；旧无 profile 私有 Run 仍拒绝续跑。
- `authorize` 精确复用 `draft_execution.load_for_run` 当前 owner、租户、scope、不可变快照和来源绑定；正式 Run 返回 None，保留非 workbench/服务身份兼容。
- `prepare_resume` 只使用原 RunInput，并核对输入指纹和 RunCreated 初始输入摘要。只有真实 input/auth-required → working 唤醒可继续；初次 working 不作为重试入口。
- `drive_resume` 必须运行于现有 `run_or_tail` 租约中。先持久化当前 wake_seq 一次 dispatch 回执，再调用真实 runner。并发调用由租约尾随，同一唤醒已有 claim 即使失租、断连、崩溃也不能再次执行。新一轮经授权挂起/唤醒可产生新的 wake_seq。
- `project` 是纯权威状态投影，可在已有 session 中读取，不进行另一个写事务；`refresh` 是变更后可选的 CAS 回执同步，保留外部 ACK/revision 和私有 binding，并同时约束 Run.last_seq，避免迟到刷新覆盖新状态。COMMITTED 仅表示调试命令已有回执；`execution_status`、`run_state`、`terminal` 区分等待输入、审批、未知、取消和完成。`quality_capture_ready` 仅是固化预览前置，不授予质量通过或发布资格。
- 续跑默认最多 180 秒；无未决写则超时 failed；有 TOOL_EXECUTING 未落结果的写则复用 `record_unknown_result` 进入原人工对账路径，不盲重试。取消复用现有产品 API，重复取消沿现有幂等 200 行为。

实际 runner 专项覆盖暂停→schema 输入→原事件重放完成、同一原始输入、无正式版本、双并发一次执行、持久 claim 后未知不重投、超时关闭、未知写对账、快照/输入/rollout/租户/主体篡改、当前 ACL 撤销、坏/关闭 profile、旧单次草稿拒绝、正式服务身份兼容和实际 ACK→取消 API。

验收日志：`docs/evidence/r2-governed-draft-20261106/c-lifecycle.log`。Ruff 与模块 strict mypy 通过。两个失败中间日志分别保留未 ACK 时既有 workbench 锁的正确拒绝，以及测试起初误假设重复取消为 409 的修正；未放宽锁或更改取消状态机。用户须先确认初次调试回执再管理同一 Run，ACK 不意味着 Run 已完成。

不宣称本地 LLM 自主选择工具、生产调度、任意历史 checkpoint 回退或完整 R2；生成模型、审批身份细分、质量链与真实 UI 整链由本批其他角色及父集中验收。
