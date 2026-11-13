# D 发布与回滚功能收口（2026-11-06）

本批补实际操作断点：发布页只在首次挂载时读取 URL 中 Agent/版本/质量引用；同组件路由切换后仍显示旧目标与旧报告，已有发布页接收新回归报告时也不能重新预填。

现已在 AgentLifecycle.vue 中加入同路由更新保护及目标重读：

- 切换目标清旧版本、评测/结构检查、对比与资源令牌，重新读取当前授权版本，只选 URL 精确 Agent/版本。
- 新 quality_ref 仅作为精确版本的待核验提示，不自动请求评分、不发布、不执行回归。
- 目标拒读/不可见保持空态，不回退旧 Agent 或旧通过结果。
- 读取中、待确认发布或未知写结果时禁止同组件切换，保留原确认/恢复上下文；不会因改 URL 解锁或重投变更。
- 原服务端质量闸门、0%白名单候选、灰度与回滚状态机不变。

唯一生产修改：apps/console-web/src/views/AgentLifecycle.vue。新增 apps/console-web/tests/browser/r2-functional-release.test.mjs。

验证：新增页面契约 3/3，加既有 r2-mainline-release 与 r2-local-gaps-release 共 10/10，通过日志 docs/evidence/r2-functional-20261106/d-release-browser.log。这些契约使用 mock HTTP 与显式 router 调用模拟同组件导航，不冒充实际业务端到端。共享真实 fixture 由父管理，D 未新开测试服务。类型结果见 d-release-types.log；父统一固定候选与真实主线验收仍是集中出口。

关联原型条目：console.release.02 / .04 / .05；不将本次局部操作修复标为全部 Console 或 R2 完成。未提交推送。
