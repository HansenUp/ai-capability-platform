# E：交互/合成写来源质量与发布闭环（2026-11-06）

交付新增 `runtime/quality/governed_replay.py`，并接 `quality/datasets/regression/report/source_contracts` 与 `api/quality_capture`。复用B/C来源validator、D真实执行及父私有/质量Run授权解析，不复制审批、不伪造事件或终态。旧纯文本/RAG/只读工具/TXT/独立生成资格保持。

## 显式契约

必须配置 `quality_governed:{policy:'local-governed-replay-v1'}` 并开启本地 `RUNTIME_GOVERNED_QUALITY=1`。交互和写分别使用已有固定draft_lifecycle/draft_tools配置。无optin、非公开结果、旧internal交互来源、不兼容/混合来源继续拒绝。

新scope为 `local-governed-interactive-and-synthetic-write-quality-v1`。policy.governed_replay固定字段：interactive为B.RULES或null、write为C.RULES或null；comparison=`exact-final-text-and-bound-new-execution`、approval_reuse=`never-copy-source-approval`、unknown=`reject`，require_all_governed_cases_passed必须true。独立所有源均核验且通过，不能低阈值稀释unknown。

报告 `governed_evaluation` schema=`local-governed-replay-report-v1`，包含source_types、selected_count/verified_count/passed_count、policy_digest与cases。case的interactive_evidence/write_evidence取**实际新child验证结果**，写source_run_id等于child Run且operation不同于冻结来源。待审批child没有尚未取得的新执行证据。管理摘要剥除cases及所有回答/原Run/子Run/审批与operation身份明细。

## 实际行为

- 交互来源绑定原输入、请求prompt/schema、用户显式冻结的实际answer、事件顺序和公开结果。新child真实运行到request_user_input，按冻结prompt/schema核验后通过真实provide_input提交answer，再真实runner继续，精确最终文本及stable输入来源一致才通过。
- 写源和每个child各自验证真实broker、异人批准、执行时有效参数摘要与期限、新operation执行结果和当前权限。初始新child停在auth-required，报告不可发布；新异人批准后由owner显式continue，再次执行。原批准仅作冻结来源证据，不授权child。
- 自然审批到期不抹去当时合法执行事实；当前owner或记录approver撤权则报告失效。相同operation/旧审批、自批、未知、人工对账伪装成功、最终answer篡改均不能取得发布资格。
- 冻结/兼容预检/回归/报告/服务发布重验原capture digest及完整source事件hash。私有source原DebugAttempt result.run_id、snapshot_digest、marker和实际快照继续严格绑定，不能因同名formal版本回退而绕过已破坏私有绑定。
- 拒绝从governed quality child重新固化，避免将派生执行当新原始来源并形成递归基线。

## 定向验证

证据目录 `docs/evidence/r2-governed-replay-20261106/`。

- `e-quality-final-verified.log`：2条真实HTTP整链（交互及写）通过；含source执行→显式capture/freeze→新child实际执行→报告→Runtime100%发布→发布后重验。写新审批前零新增执行/报告阻断；审批后新增执行一次；重复continue不执行；自然到期仍认可历史合法执行，owner/approver撤权、自批与交互回答篡改阻断。只用于后端集成验证，不能算真实产品UI。
- `e-quality-regression.log`：新旧质量定向组合88通过、1既有Starlette warning。
- `e-mypy.log`：6个共享生产文件strict检查通过。
- `e-ruff-final.log`：本角色变更与专属test静态检查通过。
- `e-quality-initial.log`保留首次2个测试末尾summary闭包局部变量遮蔽失败；此前两条实际发布已走通，仅修测试变量名后原样通过，不隐去初始记录。

本角色没有启动长期服务、下载模型、提交推送或接真实业务。最终Console双端门禁、页面交互、独审和固定候选由父统一验收；本交付不标记完整R2完成。

## 派发回执补充

父/H发现待新审批child尚无write_evidence时UI无法识别类型，以及丢响应后Run仍working但child已RESUMING时页面可能误给继续入口。已最小新增governed view/evidence顶层evaluation_scope；每governed child始终包含execution_kind（interactive/write）、dispatch_state（真实QualityRegressionChild.state）及continuation_available（仅auth-required派发回执、Run working且parent EXECUTING）。这是UI操作提示，不替代continue接口的当前授权、seq、租约与CAS。

`e-dispatch-receipt.log` 2条实际链增加验证：新审批后working提示可继续；模拟已持久RESUMING但执行回执丢失时不可继续且未完成Run不可评分；Run已completed但派发回执残留RESUMING仍按真实完整事件评分通过。历史普通quality视图不增加这些字段。Ruff与新增mypy复验见相应日志。
