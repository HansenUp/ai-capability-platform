# G 独立安全复核：模型与受控交互草稿

范围：只新增 `services/runtime/tests/test_r2_governed_draft_security.py` 和本报告/证据；业务实现由父 agent 修改。未委派、未下载、未提交推送。仅临时测试 SQLite、签名合成身份、内存本地工具效果。

## 独立发现与修复复验

1. **同名正式快照的 hook 进入私有草稿回答。** `/input` 虽先验证私有快照，`loop.user_input._answer/_reconcile` 的 `_agent_of` 仍按 agent_id/version 查询正式版本。创建同名正式版本并配置 post_tool hook 后，真实私有回答的 tool.result 出现正式 hook 记录。父修复 `_agent_of`：识别 marker 与反向 DebugAttempt 绑定，使用实际签名用户 token 重验并解析原私有快照，输入/对账/凭据共用，不构造虚假身份。原测试原样复验通过。
2. **工作台替代路径在撤权后仍能登记回答。** `/v1/workbench/attempts` 的 answer 分支未调用私有草稿当前授权；撤权后仍返回 PREPARED/request_seq 并占锁。父在 pending_action 入口统一私有快照授权，credential 同样适用；只有 approve/reject 使用受限审批授权。原撤权登记测试及“登记后撤权、执行前重验”均通过，未写 INPUT_PROVIDED。

原始失败保留：`g-same-name-hook-initial.log`、`g-workbench-revoke-attempt2.log`。首次工作台测试追加文件时出现无效 UTF-8/NUL 尾部，诊断文件 `g-test-append-invalid.bin` 与 collection 日志保留；已恢复完整源码前缀并通过 apply_patch 重建新增段，最终源码严格 UTF-8、无 NUL、AST 通过。诊断二进制不是源码候选。

## 最终验证

命令：`.venv/bin/python -m pytest services/runtime/tests/test_r2_governed_draft_security.py -q`

最终 **13 passed，1 个既知 Starlette 弃用 warning，5.56 秒**，见 `docs/evidence/r2-governed-draft-20261106/g-security-final.log`。Ruff、git diff --check 和本测试源码 UTF-8/NUL/AST 检查通过。

覆盖：

- 真实 HTTP 调试登记/执行/ACK 后，同一私有 Run 输入与续跑；同名正式模型/工具/hook 不替换原快照。
- owner 撤权后禁止 input、Run/content/events/stream；草稿回执仅提供 content_available=false 元数据。
- 异人审批前后仅 approval 投影，无模型请求、模型答案、完整上下文或工具结果；审批者不能代 owner 续跑。
- 审批前零执行，批准后 owner 原 Run 执行一次，重复续跑不产生第二效果。
- owner 或 approver 撤权阻断批准；owner 在批准后撤权仍阻断实际派发。
- marker、快照回执摘要及原 RunInput 篡改均拒绝恢复。
- 真实 broker 未知写仅一次效果后挂起；自动续跑拒绝，显式人工 skip 后原 Run 完成且不重复写。
- 工作台撤权登记与登记后撤权执行均拒绝，无回答事件写入。
- 独立生成显式 null、坏配置与混合 RAG 配置拒绝，不回退合成回答。

这里的“真实”指实际 Runtime HTTP/API、数据库、事件日志、runner、broker、租约和授权机制；LLM 推理真实性由 B/E 与父最终组合验证。本 G 专项没有调用真实模型、没有真实业务工单、没有真实 IdP 服务，也不证明所有 R2、生产环境或完整 UI 已通过。交互/写工具不自动获得已有只读/RAG质量资格；实际页面和固定候选验收仍由父统一记录。
