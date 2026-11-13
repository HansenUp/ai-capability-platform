# Console收口D：Run与草稿调试

日期：2026-11-06。作者交付；浏览器集中验证与独立审查待主agent执行，不声明39项或R2整体完成。

## 实际修改

- Runs分离未应用身份、未读取、读取中、已授权空结果与读取失败。筛选变化清列表/游标，重新读取不把旧行当当前结果。列表局部横滚；Run主标题、区块导航、详情/事件/定时层次与原型对齐，保留旧只读副标题兼容现有导航。
- 检查点恢复请求发出后保留原Run未知等待；任意成功读取working诊断不再清锁。只在原Run权威终态读回后出现显式结束等待按钮，不允许回退序号或重投历史工具。
- 定时写入保留原ID/Agent/版本/到期时刻/原指纹，列表缺项不能清锁，额外GET原ID精确回执。状态满足原动作条件后仍需显式确认才能结束等待；404或仍PREPARED的未知执行保持锁。正常200也验证回执范围、指纹与动作状态。
- DraftDebug身份就绪须等签名身份、可管理草稿目录和本人调试账本全部读取成功；目录401/403/404清旧身份/版本/输出/样例。流读取撤权同样清旧内容，停止流读取，不凭错误继续显示旧结果。摘要读取绑定当时选择对象；超时有明确错误，写结果未知继续原登记恢复。
- 草稿区块导航、未核验/无草稿/未读取样例/授权空样例分开；局部390px样式和label/focus语义保留。AgentDebugPreparation无Agent/版本时明确未指定，不猜测版本或调用执行。

## 当前批视觉证据

实际用view_image检查主agent保存的09-runs-before.png、10-runs-live.png、11-draft-before.png。09为正常Runtime但未应用身份；10为签名本人列表；11为草稿初始未核验。原型解码Run/Console用于布局和规格比对。代码增加层次/局部横滚是基于这些当前截图，修改后截图与390px验证仍待集中运行，不能把作者源码检查当视觉通过。

## 定向检查

- `node --test apps/console-web/tests/run-readback.test.mjs apps/console-web/tests/run-inspector.test.mjs apps/console-web/tests/draft-debug.test.mjs`：30通过（新增4个读回边界，既有26个诊断/草稿契约；不可与集中全量重复相加）。
- `apps/console-web/node_modules/.bin/vue-tsc --noEmit -p apps/console-web/tsconfig.json`：通过。最后微调后再次跑新增4条＋类型检查通过。
- 新增`tests/browser/r2-console-closeout-d.test.mjs`4条，Node语法检查通过，未由作者运行浏览器：未知restore读working不解锁、定时缺原ID/精确404不解锁、草稿目录403不就绪、草稿stream撤权清旧输出。

## 39项范围与保留缺口

| 编号 | 本批覆盖 | 仍不声明完成的范围 |
|---|---|---|
| console.runs.01 | 未读/空/错误/筛选/分页上下文及列表层次 | 成本和provider计量未接；无虚构模式/成本 |
| console.runs.02/03 | 状态路径/事件区块及横滚层次 | 七状态/十四边和真实事件契约不变，不补猜缺失轨迹 |
| console.runs.04 | 未知恢复不因只读working解锁 | 仅当前最后检查点续读，不支持任意历史或native checkpoint |
| console.runs.05 | 故障证据与演练入口保持 | 本批不重复杀节点、不把lease纪元当新演练验收 |
| console.runs.06 | 定时原ID回执、未知锁和明确状态 | 本机有限内存JWT授权，非生产无人值守调度 |
| console.debug.01–05 | 草稿隔离通道身份/目录/回执/输出清理和样例空态 | 原始thinking、完整真实模型草稿/共享评分、精确成本不因本批UI变化升级 |

前端等待只限当前页面；持久化业务准入和幂等仍由既有服务端负责。重新加载或换身份不能被描述为已证明旧写无效果。本批未改共享Run helpers/ContextMeter/RunOutcome、后端、路由或全局CSS。

## 文件摘要

- `apps/console-web/src/views/Runs.vue`：`8e323543d21ba0fc716ee178261429add63c9d374252486872768025c76815e3`。
- `apps/console-web/src/views/DraftDebug.vue`：`c6066c8222e7952f525ea59b01522d956372d766de08da9dcc369991af41cada`。
- `apps/console-web/src/views/AgentDebugPreparation.vue`：`83de9dfabe0b97c3b0e480ff280b321c95fe00fb6ada437dd72048f403f71ba4`。
- `apps/console-web/src/run-readback.ts`：`bc63535744ed8976ecff282a01821be24a96defda14b9501019184fbfd427568`。
- `apps/console-web/tests/run-readback.test.mjs`：`7f65d67ab015f33f5c3566a65f2c07e2ad2b29a63b8c0ca3bbc8374be03053c5`。
- `apps/console-web/tests/browser/r2-console-closeout-d.test.mjs`：`866db1b3d99cb364316306dc3f50df63fc7651653c56c2e159c87f7ccc8401ef`。

### H 独审后补修：身份重应用不得解除未知写锁

- `clear()/apply()` 仅清旧读取内容、标识可见性、预览及表单，不清原恢复/定时未决锁；相同令牌重应用或切换身份均不能绕过。
- 未重新取得精确原 Run inspector / 原 schedule GET 的服务端读取授权前，仅显示泛化未决提示，不展示旧对象标识。精确授权回执及匹配原 ID 后才显示标识和满足既有状态条件的显式收口按钮；没有解析令牌文本来冒充验签主体。
- 所有恢复/定时写函数同时检查两个未决锁；observe/ACK 也不得覆盖原未决操作。原对象只读读取仍允许。
- 定向 30 项 node 测试再次通过；D 浏览器定时用例补身份重应用后隐藏标识、禁用新预览，H 独立用例覆盖 Run 重应用绕锁路径。浏览器仍交主 agent 集中执行。

- H 二次复核补修：恢复/定时写返回 401/403/404 时清旧读取内容、标识可见性、预览/表单和已应用凭据就绪状态，仍保留原未知锁及 opaque 原操作。新增 D 浏览器负例验证恢复写 403 后清轨迹、隐原 ID、重应用仍阻止新写。类型检查和浏览器文件语法检查通过；待主 agent 集中浏览器验收。
