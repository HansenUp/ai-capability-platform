# D：正式Run到质量固化的可信交接

2026-11-06，主线阻断：正式Run页面缺少将实际Run/Agent版本/最后序号交给评测页的产品入口，用户需跨页手填。独占文件：Chat.vue、Runs.vue、新run-quality-handoff.ts及D tests；未改质量页、SDK或后端。

## 当前交付

- 调试台和Run详情增加“将此正式Run固化为评测用例”，仅实际已读completed Run、精确当前Run ID、Agent/version与run.created一致、事件1..last_seq完整且同Run时提供。
- 链接仅含run/agent/version/last_seq，无正文、访问令牌或通过资格。下一页重新应用身份并读取来源，是否本人/public/model-free/纯文本由既有capture服务端最终核验；不自动固化。
- 调试台额外要求当前验签本人、写账本已就绪且当前写已收口；未决写锁保持。Run页存在未知恢复/定时操作时不提供入口，未改变恢复/定时锁的解除规则。
- 新读取、读取失败、身份输入/应用、Run/Agent筛选变化和路由变化立即撤销旧入口。同步epoch阻止身份输入改变后迟到读取重新激活旧入口。只有明确重新读取才能恢复。
- 发布页Agent提示明确0%候选的当前主体白名单要求，以及正式Run与隔离草稿私样的证据区别。

## 验证

9项定向Node通过（2新交接+既有Run列表3/恢复读回4）；Console vue-tsc两次通过；新browser/r2-mainline-handoff.test.mjs语法通过，2项浏览器交主agent集中运行，未自行起服务/全仓。

浏览器规格分别验证Run页只用实际版本、不信任URL提示、改RunID/身份/缺事件/撤权移除入口、无写入；调试台验证当前本人且完整事件、外主体/事件缺口不得交接。真实整链由主agent/B在formal隔离环境统一验收，作者未将HTTP fixture测试当实际全链证明。

## 保留边界

这只是资源提示及页面衔接，不证明来源符合完整quality策略、不扩大权限、不授权发布；工具/附件/检索或真实模型来源仍需服务端拒绝。当前入口最多接受1000条完整已读事件，超限不猜测。SDK WorkbenchRun未声明agent_version，但真实RunView返回该字段，helper从unknown对象严格校验，不从route或当前创建表单补版本。
