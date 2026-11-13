# R2 功能收口 E：运行记录与恢复衔接

已实现，待父 agent 统一集成验收。对应 console.runs.01–04/06；不宣称这些条目完整完成。

实际缺口：Runs 手动编辑身份字段时仍保留已应用 credentials，可继续使用旧授权读列表/执行恢复；修改 Run ID 后仍显示原 Run 的详情与恢复诊断，容易将当前定位与操作对象混淆。

修改仅 `apps/console-web/src/views/Runs.vue`：身份字段变化同步撤销页面旧授权、清轨迹/列表/Run ID/定时输入，需显式重新应用；未知恢复/定时写锁保留，不重发。Run ID变化立即清旧详情与恢复预览，晚到的旧定位事件响应拒显。待审批Run提供同对象审批入口，待输入及终态提供明确后续说明，同Run调试台继续核对链接复用现有业务页；未新增取消/恢复状态机，不暗示终态可回退。

验证：新增 `r2-functional-runs.test.mjs` 三项HTTP mocked页面契约通过：身份编辑即清旧授权、定位变化即清旧详情、同对象审批衔接无后台写。与既有 `r2-run-console.test.mjs` 两项组合共5/5，后两项读取本批真实合成服务验证诊断和零写预览。仅三项mock明确不算真实主线端到端。Run inspector/readback/list-statistics既有17项单元通过。

证据：`docs/evidence/r2-functional-20261106/e-runs-browser.log`、`e-runs-unit.log`。全局vue-tsc初次遇G并行编辑QualityWorkbench语法中间态，未归因E/未修改他人文件；稳定后重跑vue-tsc通过，日志 `e-runs-types.log`。共享fixture由父管理，无自有监听服务；浏览器正常关闭。未commit或push。

独审补充：H发现 `readDiagnostic` 响应后只重验身份generation，未重新匹配当前Run定位/selected对象。已补双对象检查，晚到旧诊断明确拒显。新增挂起诊断→注入定位输入事件→释放旧响应的契约，压测即使普通busy控件被禁用时的响应不变量。最终4新增mock+2既有合成读取6/6通过，日志 `e-runs-browser-final.log`；初始5项日志保留。
