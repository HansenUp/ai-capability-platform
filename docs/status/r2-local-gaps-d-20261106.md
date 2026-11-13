# R2 local gaps D：可信 Run 列表与当前页窗口

范围：console.runs.01，补充 runs.04/06 边界。仅 Runs.vue、run-inspector.ts、独立 run-list-statistics helper 与 D 测试；未改后端/SDK/ContextMeter。

- 列表直接显示 Runtime mode 与 elapsed_ms，耗时仅在 recognized terminal 状态且 elapsed_scope=created_to_terminal_including_wait 时采用；旧响应、坏数值、非法 mode 均显示未知。序号必须安全非负整数，重复 Run/非法七状态拒绝整页。
- Token 不自动请求逐条诊断。仅用户显式读取当前 Run 完整 inspector、run_id 与列表 last_seq 精确一致、tokens 为安全非负整数时展示。成本始终未知。刷新、翻页、筛选、身份变化和撤权清旧诊断证据；增量轨迹刷新也清旧诊断。
- 下一页替换当前最多20条窗口；统计明确当前筛选当前页，展示七状态合并计数和已知耗时条目数，不推全量成功率。筛选中途变化的旧列表响应不显示。
- 未授予恢复资格的 checkpoint 明确服务端资格边界；保留七状态、当前owner最后检查点恢复、未知双锁跨身份不消失，以及已有有限内存定时授权/重启重新授权说明。没有实现任意历史恢复或生产无人值守调度。

验证：17 项定向 node（run-list-statistics/run-inspector/run-readback）通过；vue-tsc 通过；新 browser/r2-local-gaps-d.test.mjs 语法通过，待主 agent 集中运行。浏览器规格覆盖列表metadata无需N+1、显式完整诊断Token绑定、翻页清旧证据及窗口替换，未启动服务或浏览器。

剩余：服务端全量聚合、精确费用、生产持久调度、任意历史恢复不在本地实现范围；本条不应因此从partial宣称全量完成。
