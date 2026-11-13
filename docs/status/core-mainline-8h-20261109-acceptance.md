# 三路核心研发8小时窗口验收（2026-11-09—10）

固定窗口：UTC 2026-11-09 12:40—20:40，北京时间11月9日20:40—11月10日04:40。窗口已结束，截止后仅有界写回收尾；自动化已由应用确认PAUSED，不重置窗口。主线及平台整体未完成。

## 结论与实际主线位置

本轮交付了工具配置与质量适用性一致性、多轮原human来源、独立模型选择、无损提示投影、原始提案witness/人工保存前复核、结果收取强typed来源CAS及unknown无Run的页面逻辑取消。最终修复候选的软件与实际冷握手通过。**本轮没有新增实际模型生成或新自然语言完整主线通过。** 旧V21/C05文本场景及表单真实模型完整闭环保持历史有界通过，不能外推通用自然语言准入或完整R2。

本轮独立C02唯一真实UI START返回unknown/unavailable，未取得必要澄清；权威原行无managed_run，受管Run、受管model.request/response均0。根因是实际Runtime definition遗漏22/24/25原生pins，Console严格握手在Run创建前拒绝。原案例已消费，未重发；随后仅原Turn一次实际UI逻辑取消，完整input/result保留，状态cancelled，不证明物理停止模型。C03/C04及原工具/多轮组合在纯表达性阶段被阻断，输入和判据未改，未消费模型。

## 固定候选与必要验证

最终归档：`docs/evidence/core-mainline-8h-20261109/v25-fixed-candidate5/`，2235成员，666项生产源。归档SHA `6d59c849d61a02ccc33d5dad360bb4ca5056031e31cd0cc4947da36e59ab34ee`；manifest SHA `4cfc3763ced6ef3ef52c0c02dfb949963e36db73506882020120f2058e269f51`。

| 证据阶段 | 实际结果与范围 |
|---|---|
| candidate2统一组合 | 1463 Python PASS、2 skip；93 Node PASS；双冷迁移、SDK/Console/Portal类型构建通过；0来源逃逸/模型或tokenizer尝试/源码漂移。不是最终delta重跑结果。 |
| candidate4最终生产delta | 104 Python PASS；双冷、三端类型构建通过；268候选模块、0来源逃逸/原生尝试、666生产源及2233成员0漂移。 |
| B collect/确认组合 | 21+99=120 PASS；12项相关源/测试SHA与candidate4精确相同后明确继承，不重复计算为本次执行。 |
| candidate5夹具delta | 仅新增owner-preflight helper及其23项测试，修改夹具启动hook一处；其余成员与candidate4一致，生产源无改。23项定向PASS同源继承。 |
| 实际冷启动握手 | 当前alice JWT+进程内签名，实际Runtime descriptor HTTP200；resource2/native4与Console严格契约、独立当前definition一致；无START/Session/Turn/Run。 |
| 实际冷页面 | 首页→表单→辅助搭建实际href可达；空会话说明、缺令牌禁用、1440/390截图及有限标签检查通过；全部非GET拦截、业务写0。不是NL执行或完整WCAG验收。 |

实际冷definition为 `b5e65eddcdeef29e98e1eb8e0109642ed13e5a406604100527ba18790e730fcf`。record wire8、native9、witness v2明确区分。不能把本地默认wall下的推导摘要替代实际1800秒环境摘要。

## 消除的主线阻断

- none/inherit/selected/keep保留不同语义；原Gateway目录与实际本地ToolSpec严格交集，权限/Schema变动拒绝沿用；不兼容模式明确澄清，不静默删工具或切模型。
- 完整原human/assistant历史保留；只可选择有资格的human原字段，owner/target/revision/baseline、原input digest及wholebundle绑定。助手文本不升级授权。
- native候选从原source和实际propose参数重编译校验，不能仅凭候选自摘要放行。数据中config词吞掉后续真实赋值的扫描bug已修，原4失败及丢字段证据保留。
- 运行/提案/人工保存分离；原server witness进入action payload digest；确认时重读当前资源和权限、原source及完整typed SQL CAS。缺witness不能降级到旧保存路径。
- collect使用动态native pins；等待期间Session/input/result变化均拒绝，保留并发后的当前值，不生成失效提案。原6并发失败保留。
- NoRun unknown仅完整当前GET明确无managed_run才显示逻辑取消；GET失败/abort清旧资格，取消派发消耗资格。当前后端取消保留原失败，不伪造Runtime终态证据。

## 数据、预算和质量边界

v6完整五态预算从record起超限；v8末两态超32/86 tokens，原失败保留。v7共享值池逐值可逆，v9只压缩固定SYSTEM重复；完整source/history/typed值/真实工具参数结果均保留。v9修复后实际五态分词检查通过，6144 context/512输出及原调用、时间预算未增加。原C02预估前2态及假设回复5态通过，但未把假设history冒成实际首澄清或第二Run授权。

质量仍为原本地合成适用政策，没有降低断言、样本或通过率门槛。旧单样本参考一致性不冒事实/NLI质量。无真实业务、付费模型、生产、正式通知、提交或推送。

## 当前仍未完成

1. 通用自然语言字段语义仍受有限词法声明限制；独立完整场景可能被标malformed/absent。不可继续凭增加同义词或局部测试宣称自由NL已用。
2. 新真实澄清→人类补充→原字段保留→正确提案→人工保存→目标Run→固化→新回归→合格报告→10%到0%尚未在当前候选实际通过。
3. 同字段多轮明确更正尚无显式supersedes原来源协议；不能默认last-wins或丢原历史。
4. 新工具组合和真实撤权/超时/unknown恢复的产品广度仍不足；部分仅ASGI/脚本Runner或mounted HTTP mock通过。
5. fixture启动预检失败、未发布metadata时的私有Python临时目录清理存在窄差异，列后续夹具完善；当前成功夹具按owned PID正常清理。

## 主要证据索引

- `v25-fixed-candidate4/targeted-a/targeted-report-a.json` 与 `B120-exact-source-inheritance-a.json`：最终生产delta及继承边界。
- `v25-fixed-candidate5/fixture-only-delta-audit-a.json`：最终夹具delta与成员核验。
- `final-cold-owner-preflight-safe.json`：实际冷签名握手，不把contract零计数冒DB采样。
- `docs/evidence/core-demo-8h-20261109/model-selector-sources-b/final-cold-owner-*`：独立真实只读DB与comm采样，managed业务全部0；旧fixture种子6个Run单列。
- `docs/evidence/core-next-8h-c-20261109/c02-norun-logical-cancel-first/live.json`：原请求真实恢复出口。
- `docs/evidence/core-next-8h-c-20261109/cold-current-readonly-ui-second/safe-review.json`：实际只读页面范围。

最终服务/凭据清理及自动化暂停结果在`docs/status/core-mainline-8h-20261109.json`收尾更新；未完成不能因到时标为完成。

## 已完成的有界清理复核

两次owner进程55687/73936均SIGINT收原cleanup回执exit0。独立采样精确6个归属PID均退出、51289拒绝连接、两份metadata与旧已记录私有根均删除。新夹具Runtime/Console另两端口及私有根在清理前未另留存，不宣称独立全端口/全部目录或凭据路径核验；owner清理回执与此独立采样分列。审计见`docs/evidence/core-demo-8h-20261109/model-selector-sources-b/final-cleanup-gate-scope-audit.json`。无服务/模型任务继续运行。

最终报告/计划及矩阵证据写回晚于代码归档，acceptance-matrix、implementation-plan及builder-capability-coverage的文档manifest漂移为有意写回；181行ID/实现状态不变，666生产源不变。

Builder 22项能力清单已按独立C建议追加6处有界证据/差异，所有原实现状态保持，不将mounted mock、只读入口、C04未通过或原C02逻辑恢复升级为对话建Agent完成。

## 固定窗口最终收尾

UTC20:40硬截止时无开发、模型、服务任务运行；应用返回`ai-8-2 / update / PAUSED`。截止后仅记录停止回执和未完成事实，未启动新窗口/新开发。删除该自动化的附加操作被自动审批拒绝（授权仅为暂停），未执行删除或绕过；保留已确认的暂停状态。下一批方案仅规划，未自动执行。
