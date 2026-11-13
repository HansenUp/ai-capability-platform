# D：质量子Run受控执行接线

交付api/quality_regressions.py与execution/quality_replay.py。显式quality_governed配置才走新路径；旧回归路径保留。初始执行持原Run租约，交互使用B replay_answer匹配真实pending后经user_input.provide_input提交冻结answer，再真实runner续跑；写挂起保留parent EXECUTING和child auth-required，旧审批不复制。

新增POST /v1/quality/regressions/{id}/continue，严格body为child_run_id、expected_last_seq、consent:true。owner当前授权、精确父/子/数据集/快照由父quality_access.resolve核验；持租约后CAS auth-required→RESUMING，lost reply保留不可再次派发声明。完成后按真实Run终态更新child，并跳过已完成child推进后续RESERVED。未批准/拒绝/未知不授发布资格。

验证：旧test_r2_quality_regression.py 10通过/1既有warning（d-legacy-regression.log）；两文件Ruff通过。新真实交互/审批完整链依赖B/C/E与父resolver集成，尚未在D报告声称通过；由父集中验收补证。无迁移/审批系统替代、无提交推送。
