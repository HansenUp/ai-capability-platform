# D：受控合成写工具执行策略

交付仅新文件 `services/runtime/src/runtime/execution/draft_tools.py`、`services/runtime/tests/test_r2_draft_write_profile.py` 与本报告/专属日志。未改共享入口、默认工具目录、生产调度或既有未提交内容，未提交推送。

## 固定契约

显式 `config.draft_tools={"policy":"local-synthetic-write-v1"}`，`tools=["ticket.close_batch"]`、public、mock平台adapter，无RAG/独立生成/交互/skills/hooks/发现/并行或只读质量混用。运行必须显式 `RUNTIME_DRAFT_REAL=1`、`RUNTIME_DRAFT_WRITE=1`，dev/SQLite/鉴权/local dispatch。

实际组装spec必须保留原capability/schema、write_high、supports_dry_run、requires_idempotency_key与read-only sandbox；仅接受fixture显式public版，默认注册表仍internal。组装器固定添加的原样平台read_artifact可保留，任何额外/篡改descriptor拒绝。逐调用限制1–3个唯一 `T-SYNTHETIC-*` IDs，不允许额外参数。

复用现有broker/policy/审批/operation登记，不创建新执行器或审批系统。合成效果明确是broker操作登记与合成结果，无真实业务修改；不能称真实业务写成功或自动获得旧只读质量资格。

接口：`enabled`、`bounded`、`validate_specs`（返回context证据）、`validate_input`、`validate_current`（当前签名身份与ACL）、`validate_owner_access`（不同审批者操作时当前owner明确allowlist/无限制ACL，无JWT或组/角色伪造）。这些helper不批准调用，不替代既有check_approver或快照绑定验证。

父接线：validate_local允许此专属profile；runner组装后validate_specs并记录draft_tools；实际broker调用前validate_input且执行前重验当前发起人；审批前精确私有snapshot绑定、不同审批人当前签名与ACL、owner当前明确grant，再原有check_approver/参数hash/expiry。续跑由C原Run/lease/wake契约与父接口统一完成。

## 验证

`d-write-profile.log`：30通过、1既有Starlette warning，1.61秒。覆盖显式环境、风险降级/元数据篡改拒绝、默认目录不变、合成namespace、真实gate审批前等待/参数与expiry绑定/批准不覆盖policy deny、ownerACL不推断旧角色，以及真实runner/broker批准/拒绝/unknown三分支：批准仅实际执行1次，拒绝0次，unknown执行1次后无tool.executed且进入input-required/UNKNOWN_TOOL_RESULT，不自动重试。

Ruff通过；模块strict mypy通过；专属diff检查通过。测试手工写审批事件仅用于broker层专项，不能计作产品页面审批闭环；完整API/独立安全/真实UI由父统一验收。

最初实际broker专项发现校验未考虑组装器总注入read_artifact，3项拒绝，修为仅允许原样平台descriptor；随后unknown末断言错误期待INPUT_REQUESTED，按现有权威RUN_ERROR UNKNOWN_TOOL_RESULT修正。未降风险/放宽审批/替换真实执行来使测试通过。最终30项已归档，但不代表本批/R2整体已验收。
