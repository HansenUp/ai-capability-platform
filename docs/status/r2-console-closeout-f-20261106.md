# F：调试与审批产品交互收口

日期：2026-11-06。范围：Chat.vue（调试/审批与共享工作台保留能力）、新approval-surface.ts和F专属测试。未修改SDK、API、路由、共享样式、旧审批helpers或其他作者文件；未启动服务/调用真实模型/提交推送。

## 本批截图与原型依据

已实际view_image检视12-approval-before.png与13-approval-live.png。12证明审批首屏被通用指南、任务创建等占据，主审批队列位于下方；13仅证明签名Bob实际授权的空队列，不证明有待办、影响预演或审批成功。按主agent协调的产品顺序，审批模式将通用指南折叠、队列/历史移至身份后，通用创建/会话收进默认折叠辅助区；debug/chat保留所有入口。实际填充/移动/拒绝/未知截图待主agent集中浏览器验收。

## 修复与边界

- 审批到期收口直接写原先丢响应后没有独立未知锁。现在发出前绑定原Run/seq/当前scope/主体和全部待批call+参数指纹，网络/5xx/409/坏回执保持锁；不因空队列、读取失败或原Run仍待批解锁。
- 只读恢复要求当前原scope、原Run完整连续事件、全部指定call被同主体以APPROVAL_WAIT_EXPIRED拒绝、匹配run.error且状态failed；证据满足后由本人显式结束等待，绝不再次POST。精确200过期回执可直接确认本次结果；服务器既有expected_last_seq与本机SLA不变。
- 队列/历史读取使用统一RuntimeRequestError和15秒读取截止；401/403/404清旧Run、事件跟随、队列与历史，禁止把拒绝显示成真实空页。历史投影仅Run/call/outcome/time，坏响应不接纳。
- H独立发现未知到期标识跨身份残留后，新增expiryReadable当前scope/已验账本/授权失效门控：跨身份保写锁但不渲染原Run/seq/恢复按钮；401/403/404后旧回执/verified内容也隐藏，内部未决指纹仍保存，避免空账本解锁。
- Run刷新绑定请求时Run ID与身份generation，不让迟到结果写到另一Run；使用现有SDK真实授权读取。
- Token统计仅完整连续可见事件，Usage均为有限非负安全整数且总量不溢出时才汇总；部分/未知/负数/NaN/缺计量保持未知。工具数明确标注可见事件范围；不补thinking、成本或耗时。
- 审批卡片的真实参数、持久影响预演、显式动作在诊断输出前；审批确认区有标签/焦点/Escape回原按钮，非模态不虚报aria-modal。所有未知预演仍明确不可核验，不从入参猜影响。

## 作者验证

- `node --test apps/console-web/tests/approval-surface.test.mjs apps/console-web/tests/approval-evidence.test.mjs apps/console-web/tests/approval-inbox.test.mjs`：33通过（新16＋既有17）。
- `apps/console-web/node_modules/.bin/vue-tsc --noEmit -p apps/console-web/tsconfig.json`：最终通过。
- 两个新Node/browser脚本语法检查与Chat限定diff检查通过。
- 新`tests/browser/r2-console-approval-closeout.test.mjs`共5项交主agent集中执行，作者未宣称已通过：队列/历史403清旧私密内容、未知到期只读精确恢复、确认焦点/Escape/390px、未知保锁跨主体隐藏原标识。支持CONSOLE_CLOSEOUT_SHOTS生成1440/390截图。

## 原型条目及剩余

console.approval.01–04：改善真实队列/历史与预演/动作/结果的层次、读取异常和未知写保护；本机等待时限不升级生产SLA，真实工具任意预演不在本批。
console.debug.01–04：改善输出/轨迹/上下文与Usage可信展示；不提供未验证逐Token流、原始thinking、精确provider成本/媒体计量。
console.debug.05复用上批显式质量固化入口，F未扩共享评测/通用DLP。

当前属于有界源码交付，集中浏览器与独立审查结果由主agent登记。39项与R2整体不据此标为完成。
