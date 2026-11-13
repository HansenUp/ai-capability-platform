# R2 未发布草稿本机隔离实际试跑

## 已实现与严格边界

- `api/draft_debug.py` 导出独立router，路径 `/v1/draft-debug`；主agent负责Runtime主入口挂载、Console归属/摘要重验桥接和前端。
- 此为真实调用现有 `MockHarness.open_session/run_turn` 的独立debug通道，标识`debug_*`，不是正式Run。无AgentVersion写入、无发布、无通用allow_unpublished放宽、无正式runner改动。
- 只在 `RUNTIME_DRAFT_DEBUG=1`、dev、SQLite、强制用户JWT鉴权且配置至少32字节 `DRAFT_DEBUG_CONSOLE_SECRET` 时启用；默认关闭。来源模型和Harness始终被显式mock_override确认覆盖，不调用实际模型/外部工具。只允许本地echo、无Skill，遵守0–20核心工具上限和deny_tools。
- Console prepare签名绑定真实用户/租户、attempt、source agent/version、prompt/model/harness/config、精确输入、override及60秒时效；执行还要求独立新鲜Console证明。不能由浏览器自称已获Console归属授权。
- 不可变DebugAttempt快照、source_digest、fingerprint、独立事件及私有样例持久化于迁移0013三表，与正式版本/流量隔离。源Digest算法与前轮目录一致：仅规范化prompt/model/harness/config。
- 复用workbench.user_scope和权威WorkbenchScope活动锁；两种工作台互斥。PREPARED→EXECUTING先落库，随后才调用Mock；重复执行拒绝，GET恢复结果，COMMITTED须本人精确ACK。未知执行不重投，需显式acknowledge_unknown。
- Harness强制10秒超时；若进程在EXECUTING后中断，30秒执行租约后显式reconcile仅标FAILED_UNKNOWN，不解锁/不重新执行，再由本人ACK收口。事件和最终提交均检查活动scope/状态fence，晚到结果不能覆盖已对账终态。
- SSE与since_seq读取真实持久化Mock text/usage/tool事件，原始thinking不输出；费用未知不补零。
- 显式固化样例需调试完成且已ACK、label与confirm；私有当前用户可见，不写共享评测库、不作为正式发布评测证据。用户输入没有自动脱敏保证，Console/前端应限制为合成测试输入并提示本地私有留存。

## 端点与桥接契约

1. `POST /attempts`: {attempt_id:UUID字符串,snapshot:{agent_id,version,system_prompt,model_alias,harness,config},text,source_digest,mock_override,console_receipt:{issued_at,signature}}。所有body禁额外字段。
2. `GET /attempts`：{protocol,active,other_workbench_active}；`GET /attempts/{id}`返回精确回执。
3. `POST /attempts/{id}/execute`：{fingerprint,revision,console_receipt:{issued_at,signature}}，新鲜Console证明强制。Console必须先重验当前草稿归属、状态和source_digest；变化拒绝409。
4. `/acknowledge`同fingerprint/revision，已完成无需receipt；PREPARED取消需cancel_prepared:true，FAILED_UNKNOWN收口需acknowledge_unknown:true。
5. `/reconcile`同fingerprint/revision，EXECUTING未满30秒409，过期标未知。
6. `GET /attempts/{id}/events?since_seq=0`；`GET /attempts/{id}/stream`SSE；读取仅当前scope。
7. `POST /attempts/{id}/case`：{fingerprint,revision,label,confirm:true}；`GET /cases`仅本人最近20条。

签名helper：`console_signature(PrepareBody, Principal, secret)`；`execution_signature(attempt_id,fingerprint,revision,digest,issued_at,Principal,secret)`。canonical为ensure_ascii=False、sort_keys=True、compact分隔、allow_nan=False的UTF-8 JSON。源签名字段详见signing_payload，执行签名含action=execute、snapshot_digest、真实subject/tenant。密钥/用户token不入库、不进回执。

## 本任务验证

`.venv/bin/python -m pytest services/runtime/tests/test_r2_draft_debug.py -q`：**22 passed / 1 warning**，4.31秒。覆盖真实Mock调用、两轮echo工具事件、不发布、不重复、签名篡改/时效/跨用户租户、匿名/服务身份、默认禁用、显式override、危险工具/Skill拒绝、作用域锁互斥、私有样例与显式ACK、未知结果、SSE和增量读取、崩溃租约对账与晚到fence、快照完整性。

API模块mypy通过；本任务API/DB/迁移/测试四文件Ruff check及format通过；git diff --check通过。证据位于 `docs/evidence/r2-draft-debug-20261105/`。

首次服务身份测试误用无client_id的服务账号样式用户名，按现有身份契约补client_id后通过；未改变auth实现。共享admin.py写入期间null字节导致一次整组setup失败，由主agent恢复后复验，无修改非本任务文件或放宽断言。

## 未声明完成

主agent尚需接Console可信桥接、源码变化409、前端操作与集中浏览器验收。本通道不证明真实模型/工具/Skill执行，不是完整正式Run checkpoint/故障接续；私有Mock样例固化不等于真实评测或质量闸门通过。未提交推送、未真实业务/模型接入或生产部署。
