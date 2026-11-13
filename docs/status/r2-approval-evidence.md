# R2 审批影响预演、历史与显式到期（2026-11-05）

本任务实现后端并由主agent挂载和接前端；不宣称前端/完整R2已在本任务独立完成。所有测试使用临时数据库、签名测试JWT和Mock工具，不接真实业务、付费模型或生产。

## 已实现

1. ToolBroker 在原有单条 `TOOL_DECISION` 上持久化 `impact_preview` 和 `pending_deadline`，并与当前 `call_id` / `params_hash` 绑定。保留原SSE `preview` 兼容字段，不新增第二个决策事件、不重新执行dry-run读取。预演只保留最多20个对象ID/动作、明确来源计数、截断标志和核验时间；任意凭据、备注和原异常文本不写入新持久证据。工具不支持/来源失败/格式错误保持未知，不能补0。
2. Mock `ticket.close_batch` 的真实dry-run返回逐对象close计划；原tickets/notifications计数保留。该路径不产生业务副作用。
3. `GET /v1/approvals/{run_id}/evidence` 返回当前授权可见、未解决的待批证据，重新执行现有Run读取权限；不返回输入、原始模型思维、Trace或服务凭据。
4. `GET /v1/approvals/history?limit=1..20&cursor=...` 对本人发起/本人处理记录做稳定键集分页；管理员仅本租户，reserved profile仍限本人。游标绑定人员与租户，最小输出call/outcome/时间与版本，不返回comments/input或参数正文。
5. 仅dev显式 `RUNTIME_LOCAL_APPROVAL_WAIT_SECONDS=60..86400` 生成等待截止；缺省关闭，非法配置拒绝。持久截止与批准后的900秒TTL完全分开，后续配置改变不改写旧截止。读取过期仅显示expired，不启动后台计时器或自动迁移。
6. 父agent在 `messages._check_pending_approval` 集成同步 `check_pending_deadline(events, body.items())`；过期或无效已声明截止均409，approve/reject不继续执行工具。
7. `POST /v1/approvals/{run_id}/expire` 使用 `{expected_last_seq}` 显式收口已到期待批；复用用户scope锁，未决写账本拒绝新写，全部当前待批均过期才迁failed。逐项记 `tool.rejected` reason=`APPROVAL_WAIT_EXPIRED`，并记run.error及状态迁移；不执行工具，不静默重试，不绕过租户/保留profile边界。
8. 原inbox有界读取审批投影汇总真实deadline/preview状态；超过摘要扫描上限不给出伪造汇总。成功与鉴权/参数错误均沿PrivateApprovalRoute禁缓存。

## 验证

- `.venv/bin/python -m pytest services/runtime/tests/test_r2_approval_evidence.py services/runtime/tests/test_prototype_approval_inbox.py services/runtime/tests/test_messages_and_runs.py services/runtime/tests/test_s12_approval_ledger.py -q`：**63 passed，1条既有Starlette/anyio弃用提示**。含本任务22项新测试、原19项inbox及原审批/消息/回执回归。
- 新测试验证真实Mock干跑落盘且刷新不重跑、预演最小投影与截断、参数匹配、默认关闭/显式截止、真实approve/reject过期拒绝不写、显式过期不执行、活动scope锁、陈旧序号、历史权限/分页/跨身份游标、原接口兼容。
- 三个模块 `approval_evidence.py` / `approval_inbox.py` / `toolbroker.py` mypy通过；上述模块与新测试Ruff/format通过。
- 最终日志 `/tmp/r2-approval-tests-final.log`；mypy `/tmp/r2-approval-mypy-final.log`。主agent统一保存长期验收证据。

## 异常与边界

shell追加本agent新文件尾部一度出现无效UTF-8，原字节保留 `/tmp/r2-approval-evidence-invalid.bin`；仅恢复本任务新文件已知有效前缀和确定追加内容，未改防护、断言或超时。后续共享Runtime入口导入阶段遇到其他写入中的admin.py null字节，出现63个setup错误；父agent恢复并compile确认后，按原测试条件63项通过。中间导入故障摘要已发主agent；不推断环境根因。

预演只支持明确结构的dry-run输出，不从工具入参猜测受影响对象；只有simulation:true而没有可核验对象/计数会保持unavailable。已有Run无持久证据显示未记录。截止是本机显式策略，不是生产SLA，不做自动定时执行。审批源变化/状态变化仍由既有实际批准与执行闸门复核；队列不是永久授权凭证。正式负载与复合索引验收不在本任务声明范围。

未修改共享main.py、messages.py、runner.py、state/db.py或前端，未提交推送、部署或启动长期后台任务。

## 本任务最终源码摘要

- `services/runtime/src/runtime/loop/toolbroker.py`：`512bdcce0d883d938e704c284634333d25dc180a956bd472a5ffe7179c011959`
- `services/runtime/src/runtime/api/approval_inbox.py`：`3cd86e9686c2839ad02350b7e7bd1ec68439902ec7e8a330c8ff492040b51658`
- `services/runtime/src/runtime/api/approval_evidence.py`：`588783a5de4e73f184e13d37edb3ebfde59835021df5591f784e4494bc70682e`
- `services/runtime/tests/test_r2_approval_evidence.py`：`cc1c5e4e125982ab29fd3255aba041163cb28ba144c852ea8d10965877972e22`
