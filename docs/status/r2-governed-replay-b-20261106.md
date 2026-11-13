# B：交互来源证据及真实待输入重放（2026-11-06）

本角色仅新增`runtime/quality/interactive_evidence.py`与专属测试，不修改共享API、runner、数据集或发布服务。父负责公开合成交互ToolSpec、当前身份解析与集成；D负责新质量子Run实际驱动/继续；E负责固化冻结/回归/报告接线。

显式要求`quality_governed:{policy:local-governed-replay-v1}`、原交互`draft_lifecycle:{policy:local-interactive-draft-v1}`、`user_input:true`、`tools:[]`，公开合成输入、mock平台适配、dev/SQLite/签名身份与`RUNTIME_GOVERNED_QUALITY=1`。拒绝RAG/生成模型/写工具/只读工具质量及隐藏辅助上下文混合。旧无optin交互不自动取得质量资格；默认`user_input.TOOL`仍internal，旧internal回答来源拒绝，不能洗为public。

## API与证据

- `enabled/bounded`：显式profile及环境约束。
- `validate_run(agent,text,events)`：完成后权威连续事件，唯一request_user_input、answer请求、input.provided与public成功tool.result，原call_id与顺序、prompt/schema及初始输入/执行快照摘要一致。仅一次交互；拒绝内部分类/taint、Hook/thinking/reasoning、工件外置、写工具/审批、未知或其他来源事件。
- `stable(metadata)`：仅排除原call/seq与其摘要，比较固定输入、prompt/schema及实际答案；每次新Run的随机call_id不继承。
- `replay_answer(case,new_events)`：验证冻结摘要及新Run的真实、未回答的pending input，prompt/schema必须与冻结同意内容一致，返回新call_id和冻结答案供真实`user_input.provide_input`。本函数不写任何事件，不伪造完成或直接改状态。
- `recheck_case(session,agent,principal|None,case,tenant_id,subject)`：绑定原capture及全原事件HMAC、原RunInput、完成状态与当前来源分类；本人JWT路径重新授权，服务路径仅当前明确主体授权或无限制ACL，不推断组角色、不造JWT。私有来源重验原DebugAttempt/RunCreated/快照绑定，禁止同名正式快照替代。

字段`interactive_evidence`：schema=`quality-public-interactive-evidence-v1`、policy、input_sha256、prompt、answer_schema、answer、answer_sha256、call_id、request_seq、provided_seq、result_seq及evidence_digest。答案是用户显式确认冻结的实际JSON，最多4096bytes/深度8，所有字符串/键须通过现有清洗且保持原样；不可仅冻结名称或哈希却丢正文。管理报告必须剥离含答案的cases（由E接线）。执行快照比较忽略发布bookkeeping revision，但要求原agent_revision正整数与protocol/config_digest/snapshot_digest准确。

## 验证

`b-interactive-verified.log`：**20通过/1既有Starlette warning，4.66秒**。真实私有Run先请求输入、提供答案、真实runner完成，再新建另一私有Run请求同一问题，helper返回新的call_id，经真实输入规则和持租约runner完成，稳定证据一致，无正式AgentVersion新增。覆盖重复回答拒绝、internal/taint/schema/答案/原call/顺序/多请求/unknown/artifact/write篡改、source capture/事件篡改、服务owner撤权及发布revision变化兼容。

Ruff及模块strict mypy通过。两源码严格UTF8/NUL/AST检查通过；证据均在`docs/evidence/r2-governed-replay-20261106/`。初轮16项通过保留。补充测试shell追加区曾出现无效UTF8/NUL，原通过的8313bytes前缀完整；异常二进制和collection失败保留，恢复前缀后通过apply_patch重补并20项原样通过，不归因其他agent。

本角色验证证据模块/真实运行原语，不声称完整产品固化→发布已验；最终由父统一真实UI、授权独审及固定候选验收。无提交推送、真实业务、付费模型或生产操作。
