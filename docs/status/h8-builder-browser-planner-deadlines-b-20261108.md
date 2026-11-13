# 规划浏览器真实计时与原请求恢复

新增独立 `h8-builder-planner-deadlines-http.test.mjs`，不编辑C既有两组HTTP文件或父组件。使用Playwright page.clock.install/fastForward，加真实fetch与延迟HTTP替身，不读取或mirror组件timeout常量，不实际等待数分钟，不运行native。

最终4/4通过，3.895秒。conversation与conversation-start两个入口各验证：POST挂起后推进浏览器时钟131秒，仍保持请求活跃，随后释放原回执并被UI实际采用；另一组推进361秒，观察真实requestfailed Abort事件，UI原意图保持unknown、防新POST锁定，原UUID只读读取持久回执后采用。start检查sessionStorage仅原nonce；conversation检查仍锁规划输入但只读恢复可用。每场景POST始终一次，无其他业务写，token未进存储。HTTP全mock，未启动新夹具或模型。

父最终预算由330调整为360秒，覆盖30秒上下文目录+最多300秒planner及回执余量。首次按331秒超界时恰与新360预算不一致，失败日志planner-browser-deadlines-first.log保留；随后实际Abort已触发，但脚本误要求conversation unknown后token输入解锁，按真实合同修为规划仍锁而只读按钮可用，第二日志planner-browser-deadlines-360-final.log保留。最终日志planner-browser-deadlines-360-recovery-final.log单独4/4通过，不把旧结果重复累计。

本次只验证慢规划POST的实际浏览器等待与未知恢复行为，不声明服务性能达标、不延长取消/GET预算、不声称超时后模型物理停止。取消和普通GET的原短预算由父源码保持，本独立脚本没有另作它们的边界计时证明。
