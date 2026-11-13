# D：草稿编辑版本绑定（2026-11-07）

AgentBuilder.vue和AgentLifecycle.vue两处产品保存入口记录读入草稿revision，保存提交expected_revision；新ID/版本提交0避免覆盖已有版本。成功后采用响应revision更新基线，包含资源挂载的专用保存路径。Builder的409保留输入并提示复制修改后显式放弃重读，不转成不明写结果；Lifecycle沿用确定拒绝处理，不锁死未知回执。

兼容边界：旧服务器/历史mock响应无revision时省略expected_revision，维持旧客户端语义，不声称该路径有CAS保护。正式本批Console返回revision。所有权仅两视图，未改共享客户端或API。

定向vue-tsc检查通过。真实双页面保存/冲突/重读验收由父统一启动服务后执行，本文不冒称浏览器通过。未提交推送。

独审补充：E发现Lifecycle切换身份可保留旧revision基线。已将草稿key绑定用户/角色/租户与ID/version，并在成功切换身份时清空revision；Builder基线同步绑定entryScope。修改后vue-tsc通过；跨身份专项交E独立验证。

新增专项：真实双页面Builder冲突/重读保存（父运行）；Lifecycle跨身份mock页面契约（父运行）；挂载保存CAS基线透传/返回revision/409确定拒绝纯客户端专项1通过。父首轮双页脚本在step4读取隐藏step1字段超时，已修为显式点击基础信息步骤后核对，不涉及产品变更，初次失败由父保留。
