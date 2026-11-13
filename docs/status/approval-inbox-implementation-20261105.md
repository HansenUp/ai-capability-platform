# D：真实受限审批收件箱实现记录

日期：2026-11-05（Asia/Shanghai）。本任务仅修改自身新增API、测试和本报告；主agent负责将router挂载到Runtime入口、前端接入及最终集成验收。未修改既有 /v1/runs、messages、SDK或审批状态机，未提交推送、真实接入或生产部署。

## 实现

- `services/runtime/src/runtime/api/approval_inbox.py` 导出 `router`；`GET /v1/approvals?limit=1..20&cursor=...`。
- 必须启用强制用户鉴权；未启用返回503，匿名/伪造/过期令牌401，服务令牌403。用户角色不额外虚构；复用 `current_principal`、`approver_denial`。
- SQL在分页前限制同租户、非本人、`auth-required`，排除 `f4-data-query`、`synthetic-sales`、`synthetic-analytics` 等仅本人可读profile。管理员亦不能绕过这些条件。
- 只选取run_id、agent_id、agent_version、state、created_at五列，最多读取limit+1条；无全表加载、工具payload、发起主体、输入、Trace或事件披露。
- 游标以created_at/run_id倒序键集分页，绑定租户和人员主体，每次重新核验身份、资格及当前Run状态；无总计或快照保证。未知/重复查询参数拒绝，不能通过tenant/subject参数扩大范围。
- 响应 `{items, next_cursor, snapshot_guaranteed:false}`。每项含五列及 `pending_deadline:null`、`preview_status:'unavailable'`。现有900秒是批准后TTL，不是待批截止；未伪造倒计时或影响预演。
- 成功、401、403、422等响应均为 `Cache-Control:no-store` / `Vary:Authorization`。独立APIRoute保留现有HTTPException处理链和标准参数校验结构。
- 队列不是授权凭证；详情、批准/驳回仍由原有run_reader/工作账本重新验权。原GET /v1/runs继续仅本人列表，审批资格不延伸为终态全日志访问。

## 定向验证

- `.venv/bin/python -m pytest services/runtime/tests/test_prototype_approval_inbox.py -q`：**19 passed，1条既有Starlette TestClient弃用warning**，2.07秒；最终日志 `/tmp/prototype-inbox-tests-final.log`。
- `.venv/bin/ruff check services/runtime/src/runtime/api/approval_inbox.py services/runtime/tests/test_prototype_approval_inbox.py`：通过。
- `.venv/bin/ruff format --check services/runtime/src/runtime/api/approval_inbox.py services/runtime/tests/test_prototype_approval_inbox.py`：2文件已格式化。
- `.venv/bin/mypy services/runtime/src/runtime/api/approval_inbox.py`：1文件无错误；日志 `/tmp/prototype-inbox-mypy.log`。

覆盖真实签名测试JWT验签、跨租户/自批/服务身份拒绝、保留profile排除、最小披露、分页同时间排序和跨身份游标拒绝、状态变化与资格撤回重验、SQL有界/投影、原列表与终态读取权限不扩张、所有鉴权和参数错误的防缓存头。

## 异常与剩余范围

追加第14项测试时，新测试文件尾部读取到二进制/非法UTF-8，Ruff与Pytest收集失败。保留原始异常文件 `/tmp/prototype-inbox-invalid-append.bin` 和失败日志 `/tmp/prototype-inbox-tests.log`；仅对本agent新建文件，保留已知有效前缀并恢复本次追加的确定原文，未改文件防护策略、断言或超时。恢复后最终19项与静态检查通过；不能据此断定异常根因。

完整持久影响预演、服务器待批截止/超时状态、独立审批历史检索仍未实现；不可将收件箱完成等同原型审批中心全部完成。查询虽有界，正式规模下的复合索引与负载验证仍需单独评估；本轮未声明性能或生产验收。
