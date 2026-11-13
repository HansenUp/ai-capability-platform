# R2真实隔离草稿产品交互：D（2026-11-06）

已完成显式选择本机Mock/本地真实隔离执行。默认保持旧Mock协议；真实模式单独确认，发送execution_mode=local_real且mock_override=false，不静默发布，不删配置。RAG/执行约束不再被Mock适配提示错误阻断；写工具/Skill/人工交互等有界不支持项前置说明，后端签名快照校验仍权威。

继续复用登记→确认→执行一次→只读恢复→本人收口状态机。真实执行请求超时延长至200秒，已发出请求结果未知时不能重投；mode选择在未决登记/未知期间禁用。恢复精确回执恢复实际mode/Run标识，不构造第二次执行。

真实结果展示Run ID/状态、实际text/usage/耗时，费用明确未知。新增“读取真实隔离Run来源”，直接读取当前授权native Run事件并校验序列、首created Agent/version及isolated-draft:attempt绑定；复用RagSources显示实际检索/生成引用，另展示真实工具/模型事件轨迹。拒读、身份/目标/模式变化清旧来源与导航。

只有COMMITTED、run_state=completed、本人ACK、当前身份/账本可用时显示“将此真实隔离Run固化为评测用例”链接，导航仅携带Run/Agent/version资源提示，实际固化/冻结/回归仍由质量工作台显式操作。真实模式不使用旧Mock私有样例作为质量证明。0%候选入口保留，正式回归/发布门禁未放宽。

## 文件边界

- views/DraftDebug.vue
- draft-debug.ts / draft-debug-readiness.ts
- tests/draft-real-execution.test.mjs（新）
- tests/browser/r2-isolated-draft-ui.test.mjs（新）

未改后端/共享SDK/父夹具/RagSources或其他作者文件。

## 验证

- 新5项+既有22项helper/导航单元共27通过：d-draft-unit.log。
- 新3项页面契约+旧6项Mock页面契约共9/9通过（11.79秒）：d-draft-browser.log。新项覆盖显式模式与payload、来源与ACK后固化入口、丢响应只读恢复及撤权清证据、写工具拒绝。HTTP mock页面契约与真实整链分开计证。
- 最终Console vue-tsc --noEmit与定向git diff --check通过：d-draft-types-final.log。

真实后端Run执行与产品整链由父统一验收，D不把mock页面结果冒称真实模型或工具执行通过。使用父已启动共享fixture提供页面资源；D仅拥有独立浏览器/context，现均关闭，无独立后台服务或待清理目录。未提交推送，所有D源文件现停止修改，可集成。
