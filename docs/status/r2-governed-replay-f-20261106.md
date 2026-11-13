# F：受控交互与合成写质量产品接线（2026-11-06）

交付仅Console前端及专属测试；后端、SDK、路由、共享CSS、真实业务夹具与最终候选由父/其他角色负责。未再委派、未提交推送。

## 产品行为

- Builder本地interactive/write模式增加显式“启用交互或合成写质量重放”，保存精确quality_governed政策；不自动启用旧草稿、不替换工具或洗白旧internal来源。切换/移除模式移除质量绑定，原user_input与tools仍须显式调整。
- 来源固化预览保留真实交互问题、answer_schema与用户明确授权冻结的答案，或合成写的来源Run/operation及参数/结果摘要。两类来源与旧RAG/附件/本地生成互斥。
- 回归工作台按服务端顶层evaluation_scope与child.execution_kind识别写待办，尚未执行成功时不要求write_evidence。显示每个新子Run及“前往本次回归新审批”入口，仍复用原审批页。
- “读取新子Run审批状态”先重新读取原回归receipt，校验dispatch_state/continuation_available，再读取该Run与最新last_seq。只有服务端明确可继续、原派发auth-required且Runworking时，发起人才可显式确认继续。
- continue请求只含child_run_id/expected_last_seq/consent，保持原子Run，不携带原批准或生成新的请求Run。丢响应保留质量未知写锁，以原回归GET恢复；RESUMING即使Run仍working也明确仅只读核对/取消，禁止重发。
- 提示本批每个写子Run仅一轮新审批；审批过期可显式取消本次回归，再由用户创建新回归，不自动重试或复制批准。新增取消确认调用现有cancel API。
- 当前权限丢失时清空旧质量证据、候选、回归ID及续跑入口，在父级保留明确错误提示。
- 新governed质量报告严格核对单来源政策、固定分母、逐case新子Run、交互/写证据与scope绑定。仅完整逐条通过才显示发布入口；新写证据与该子Run ID匹配。来源预览和实际新子Run的标签分开，不把源批准描述为新批准。

## 页面契约

Builder：本地执行配置interactive/write → 启用交互或合成写质量重放 → 应用所选本地执行配置。

预览/固化区域：“受控交互与写工具来源”。报告区域：“受控交互与合成写质量回归”。新写待办区域：“本次回归新审批与续跑”。

写待办：前往本次回归新审批 → 返回本人质量工作台 → 读取新子Run审批状态 → 继续已新批准的质量子Run → 确认继续本次质量子Run。单轮审批过期出口：取消本次质量回归 → 确认取消本次质量回归。

## 验证

证据位于docs/evidence/r2-governed-replay-20261106/。

|检查|结果|证据|
|---|---|---|
|新增及相关旧helper|30/30通过，新增8项|f-governed-unit-final.log|
|全Console Node|718/718通过|f-web-unit-final.log|
|新旧HTTP mock页面|7/7通过：新4、旧3|f-page-final.log|
|Console类型|通过|f-vue-tsc-final.log|
|Console生产构建|通过|f-vite-build.log|
|源码UTF8/NUL与diff check|通过|f-source-check.json|

新4页面验证：先等待新审批、固定新末序号后仅显式continue一次；丢响应只读恢复且RESUMING禁重发；撤权清空入口且无提交；一轮审批边界提供显式取消且不自动新建。HTTP模拟与H真实业务UI分开，F不把模拟页计为真实审批/发布。

## 发现与修复记录

- helper首轮29/30，唯一失败为新测试误以为移除模式会删除tools:[]；产品正确保留已有工具。仅修expected，原日志f-governed-unit.log保留。
- 首次页面契约6/6通过，之后按父/E新增派发状态契约扩为最终7/7，首轮日志f-page-initial.log保留。
- H实际写链初轮启动回归后新审批区域缺失：F初版错误读取不存在的binding.policy.scope，而实际binding只有policy_digest。现由E明确返回view顶层evaluation_scope及execution_kind/dispatch_state/continuation_available，F据此渲染并读取最新receipt，不依赖尚未成功的write_evidence。原失败由H归档，最终真实UI由H/父集中复验。

F使用H新夹具仅加载静态页面与HTTP mock，未写其真实业务数据库；所有自有浏览器上下文与engine均已关闭，无自有后端服务。源码已冻结供父集成。本交付不表示R2整体完成。
