# 8小时主线 C2：同会话真实草稿调试产品链

2026-11-07。新增BuilderSessionDebug.vue及builder-session-debug.ts，由父挂入BuilderAssistant当前目标。父拥有共享页面/main/迁移，C不另写后端状态机。复用原draft-debug.ts精确attempt、事件解析、计量与qualityHref，使用B的session-target适配接口。

## 产品链与保护

目标固定为当前session的agent/version，scope包括当前user/tenant/role及session。先读当前签名用户的全局调试账本，再在无未决登记时读可编辑source；已有登记不依赖草稿仍可编辑，避免版本转published后无法恢复本人回执。其他target忙锁不显示其配置/回执，也不登记本目标。

登记前生成并冻结UUID、源digest、输入和执行模式。所有写动作均在明确确认面板后提交，Escape取消确认并返回原按钮，未调用后台。每次用户动作取token后输入立即清空，只在该次header/只读组合内使用，不进入持久会话或localStorage。prepare/execute/取消未执行/核对中断/本人ACK分别绑定精确fingerprint/revision。未知不重prepare/execute，保留原UUID只读恢复；未收口登记持续锁父手工编辑与新会话。身份改变清旧输入/输出/令牌。未知结果ACK要求明确不重跑勾选；不承诺下游进程物理停止。

local_real表示真实调用平台隔离runner，是否LLM由草稿配置决定；界面明确Mock不会因此成为模型推理。事件/计量来自真实回执，缺失保持未知。只有COMMITTED+已ACK、实际run_state completed及来源支持时，才显示原质量固化链接，不把attempt当正式来源。质量中心的后续显式固化/冻结/实际回归还须继续操作，跳转不计作全部B2完成。

## 定向验收

前端单元总10通过：conversation6、debug4，类型检查与脚本语法通过。debug4覆盖source/target/digest、精确UUID、其他target锁不带其回执、既有formal/effect/revision边界。

c-debug-first.log最终9/9：conversation HTTP5、debug HTTP3、真实debug UI1。三个debug HTTP合同覆盖：确认Escape无POST并回焦、未知execute只GET原UUID恢复且请求一次、错target拒绝投影不登记。HTTP替身不用于证明Runner真实运行。

真实UI全由页面操作：新建持久会话→手动配置公开合成Mock-harness草稿→server diff/human确认保存→读取签名用户账本与source→冻结UUID登记→reload→只读恢复同登记→显式真实隔离runner执行→读取持久事件→本人ACK→实际隔离Run链接进入评测中心并用签名身份读取当前来源信息。prepare/execute/ACK各1次，未调用业务API代办、未mock服务端输出；没有本地LLM推理声明。1440/390截图位于shots/h8-session-debug-real-1440.png及h8-session-debug-ack-390.png，390全局无横向溢出，C已查看窄屏单列布局。

当前0.5B自然语言两例依然NO_GO，独立报告见h8-builder-conversation-c-20261107.md；本调试链是模型无关实际功能增量，不能替代自然语言Builder验收。完整同会话评测/发布由后续真实接口与产品继续接线。无真实业务/付费/生产/提交推送。
