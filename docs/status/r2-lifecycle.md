# R2 生命周期批次实现与验证

日期：2026-11-05。任务：真实可恢复的批量发布单、逐项执行、下线、实际管理员归属与可见范围配置。用户已授权R0–R2本机开发；本任务未提交、推送、真实业务接入或生产部署。

## 本任务文件

- `services/console-api/src/console_api/lifecycle_batches.py`：独立APIRouter、批次/资源claim ORM、回调注册及旧写入口守卫。
- `services/console-api/migrations/versions/0007_lifecycle_batches.py`：迁移链0006后的账本与Agent级claim表；不依赖功能开关，防关闭开关解除未知锁。
- `services/console-api/tests/test_r2_lifecycle_batches.py`：26个定向用例。

共享Console main.py、Runtime下线端点和前端由主agent集成，本任务没有修改它们。测试中调用了主agent已补expected_digest的现有publish，以及现有管理员归属和可见性服务，验证真实临时Console状态；外部Runtime仍沿用测试替身。

## 功能与状态机

1. `POST /lifecycle-batches`：显式UUID、action、最多20个明确版本；持久冻结配置摘要、来源状态、参数、逐项闸门检查和请求指纹。同UUID同参数返回已有批次，异参数409；不发布、不下线。
2. action为publish/offline/assign_admins/set_visibility。发布使用现有评测闸门，0%必须显式评测白名单；不接受绕过条件。assign_admins需要TENANT_ADMIN，与业务presentation.owner分开。visibility必须显式给groups/roles/allowlist，不能把缺失参数当作放宽访问。
3. `POST /{batch}/items/{index}/execute`：确认revision/fingerprint，重验租户、归属、角色、配置/状态、管理员/可见性资源摘要和当前闸门；先持久EXECUTING，再显式执行一个回调，绝不循环所有publish冒充跨服务事务。
4. COMMITTED为该次回调明确确认；已知4xx拒绝为REJECTED；网络/5xx/未知异常为UNKNOWN。异常文本不返回给浏览器。进程中断保留EXECUTING，不自动恢复执行。
5. `GET /{batch}`只读恢复；`.../observe`仅调用只读观察回调，确认目标状态也仅标OBSERVED（不是因果COMMITTED证明）；无证据保持UNKNOWN。UNKNOWN不可重新execute、取消或ACK。
6. `.../acknowledge`仅本人、当前revision/fingerprint和终结结果，显式收口后释放Agent级claim。COMMITTED/REJECTED/OBSERVED都不能因刷新页面自动ACK。cancel只取消未执行PREPARED项，保留已执行结果。
7. 持久claim按(tenant,agent)串行，包含同Agent的各版本及Owner/可见性操作。`assert_mutation_allowed`总查持久claim；feature关闭亦有效，存储不可用503失败关闭。主agent需在旧写入口调用该守卫，回调内部通过ContextVar只允许当前批次自己的claim。
8. 新批次API仅CONSOLE_ENV=dev且CONSOLE_LIFECYCLE_BATCHES=1；Runtime/IdP/评测源必须loopback，prod/default-off拒绝。守卫本身不随开关关闭。
9. 响应不回传冻结的原始prompt/config，发布回调结果也剔除敏感配置；只包含版本定位、参数、摘要、检查/状态、修订与收口信息。全部成功/错误响应no-store。

## 集成契约

`configure_callbacks(execute=...,observe=...)`回调签名均为 `(action,agent_id,version,parameters,op,config_digest) -> dict`。

- publish parameters：eval_run_ref/eval_passed/canary_percent/canary_allowlist；主agent用PublishIn加expected_digest并调用已有publish。
- offline parameters：request_id固定batchUUID:itemIndex；停止新Run，保留在途、历史和快照。Runtime endpoint与Console offline_frozen由主agent实现。
- assign_admins parameters：users，调用已有replace_agent_admins。
- set_visibility parameters：groups/roles/allowlist，调用已有set_visibility。
- observe返回 `{observed:bool,evidence:dict}`，必须只读；目标状态观察不是原操作的因果回执，不能变更为COMMITTED。

响应包含batch_id/tenant_id/actor/action/fingerprint/revision/status/items/created_at/transactional:false；items含agent_id/version/config_digest/resource_digest/source_status/parameters/checks/status/acknowledged/result。状态为PREPARED/EXECUTING/UNKNOWN/COMMITTED/REJECTED/OBSERVED/CANCELLED。

## 验证

- `.venv/bin/python -m pytest services/console-api/tests/test_r2_lifecycle_batches.py -q`：26 passed，1条既有Starlette/anyio弃用提示；最终日志`/tmp/r2-lifecycle-tests.log`。
- `.venv/bin/mypy services/console-api/src/console_api/lifecycle_batches.py`：1文件通过；日志`/tmp/r2-lifecycle-mypy.log`。
- 三个Python文件Ruff检查、格式检查通过；git diff --check通过。
- 用例覆盖持久UUID幂等、同ID异内容、真实发布/管理员/可见性服务、闸门拒绝、0%白名单、ACK、断连未知/刷新、不重发、最小披露、租户/主体/归属撤回、资源变化、partial cancel、跨批次资源锁、关闭feature不能解锁、锁存储失败关闭、默认关闭及非本机源拒绝。

开发时首次迁移down_revision误用文件名0006_directory，修正为真实revision0006后临时数据库迁移通过；最初资源claim在CAS前autoflush导致唯一约束异常，改为no_autoflush并在提交捕获竞争返回409，未放宽断言。追加测试时新文件尾部出现无效UTF-8，异常字节保存`/tmp/r2-lifecycle-invalid-test-append.bin`，按已知原文恢复后26项通过，未改系统防护策略、断言或超时；不能推断根因。

## 仍需主agent验证

路由与callbacks挂载、所有旧写入口claim守卫、Runtime明确下线语义、浏览器批次创建→逐项执行→恢复→本人ACK、跨服务未知结果的只读观察均需集中集成验收。本文不将进程内测试替身称为真实业务或生产验证，不把此独立任务等同R2全部39子视图完成。

## 源码摘要

- `services/console-api/src/console_api/lifecycle_batches.py`：`7d462222f06478606091bbccb1364c98c3006b42e7c24253f9739050769a5f03`
- `services/console-api/tests/test_r2_lifecycle_batches.py`：`16c58139c9a007c9f51827bde3d16ee708f42043d4a3412f1ca4cd44c8620589`
- `services/console-api/migrations/versions/0007_lifecycle_batches.py`：`8a064f52dfe560510fced2d600b4164106c4a55d0ac9f32f8523d64876f55847`
