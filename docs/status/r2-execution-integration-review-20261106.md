# R2 执行约束：Console 与前端集成独立审查

日期：2026-11-06。审查者为严格输出模块作者，本次未修改主 agent 的集成源码，仅增加独立 Console HTTP 验收测试。

## 审查范围与发现

- Console 创建/更新在存储前调用共享 validate_config；发布在Runtime推送前重验；单项/batch preflight提供execution_constraints_invalid error。保存/发布/读取仍复用现有角色、分配和租户权限。
- Runtime 创建和发布均复用共享配置校验；发布另核对输出屏障只能使用平台拥有的循环。正式Run执行仍在最早处重验，不能靠直接存入旧坏快照绕过。
- AgentBuilder通过constraintsEpoch在身份切换及加载快照时重建编辑组件；非法原文及invalid map跨字段保持，防止修改其他字段后将旧配置当作本次新值保存。
- ExecutionEvidence只读取当前身份可见同Run持久事件，Schema结果须与前一模型请求摘要一致，缺失/不匹配保持unknown；cancelled/tool_turn不标最终通过。RunOutcome分别展示单轮验证和Run终态。Schema错误码在failureDetails中使用安全固定描述；原始错误按既有权限展示。
- 当前服务端屏障保证失败输出不进入SSE/model.response/history/trace，前端没有二次解析助手文本作为Schema成功证明。

发现并报告主 agent 修复：context_metering显式null及max_input_tokens:null此前回退无限制，现已修正，HTTP测试通过。

前端待主 agent 确认修复：有资源挂载的saveMountedDraft抛普通Error，422会被AgentBuilder当结果未知而锁定，且不展示安全Schema错误详情；应与consoleRequest使用同一ConsoleRequestError 422确定拒绝语义。另建议高级JSON现有嵌套预算坏配置立即显示无效，Schema帮助说明显式type/object禁止额外属性/array items。AgentPreflight旧“草稿执行尚未实现”文案应改为本预检不执行草稿，受限草稿和正式约束Run各自说明。

## 新增独立HTTP验收

`services/console-api/tests/test_r2_execution_constraints.py`，67通过、1项既有Starlette弃用warning，1.88秒。原始日志：`docs/evidence/r2-execution-20261106/console-constraints-targeted.log`。

22种坏配置分别验证三条路径，共66项：

1. 创建422，不落Agent或Version，不调用Runtime。
2. 更新422，原快照及扩展不变，不调用Runtime。
3. 通过ORM模拟历史坏快照：发布409、不推Runtime；单项与批量preflight给error且只读；状态保持draft，原坏配置不静默改写；未分配用户仍403/404。

包含三类配置顶层null/bool/unknown、并发null/bool/0/1001、预算嵌套null/bool/未知分区/错误类型、Schema空对象/无additionalProperties:false/外部ref。

另1项验证全部三类合法配置保存/HTTP读回、扩展深层保留、未分配ADMIN拒绝、USER拒绝、跨租户不可见、preflight部分结构通过但Runtime来源仍not_checked。使用真实Console HTTP/鉴权/ORM；Runtime为仅记录请求的合成替身，本测试不是实际模型执行链。

Ruff专项测试文件及git diff --check通过。未运行全仓回归，组合验收由主 agent 集中完成。

主agent整改：context_metering显式null和max_input_tokens:null均拒绝；挂载保存改用同一ConsoleRequestError，422保持可修正状态而非未知写锁，并加前端回归；预检旧“草稿未实现”文案改为说明本预检不执行、隔离Echo不执行强约束。前端本次新增预算来源/Schema摘要绑定与并发拒绝ACK的真实浏览器已通过。后续以统一候选复现和验收报告为最终证据。
