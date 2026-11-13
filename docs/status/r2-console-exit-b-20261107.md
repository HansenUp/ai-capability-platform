# B：Console调试与运行11项本地准出核对（2026-11-07）

范围：console.debug.01–05、console.runs.01–06共11项。已读AGENTS、当前全局状态/实施计划、原型模块与acceptance-matrix。正式调试实际视图为Chat.vue，预检AgentDebugPreparation.vue，草稿DraftDebug.vue，运行Runs.vue；共享诊断与执行服务复用既有实现。未新增模型、算法或后端状态机，未改变权限/质量/未知写约束。

本报告是作者静态核对、定向实现与验证结果；浏览器、截图和最终视觉/角色组合证据由父集中生成，不把此前历史验收当本批新通过。原型181编号及39项有界统计由父统一维护。

## 11项本地准出与保留边界

|条目|当前本地可用与源码核对|本批验收出口/新增证据|保留差异|
|---|---|---|---|
|console.debug.01 流式输出|Chat的授权文本/工具事件与严格输出约束；DraftDebug显式读取/跟随持久事件，断连不自动重连|旧draft-debug页面与主线执行组合；新确认对话可键盘到达、未确认零写|严格Schema须完整验证后交付；不暴露原始thinking，不声称所有provider实时流|
|console.debug.02 工具轨迹|Chat的tool-timeline按seq列事件并details展开判定/参数/结果；草稿显示真实持久事件或隔离Run事件|旧草稿工具执行/读取专项；新页面确认和窄屏不代替真实工具执行证据|仅当前授权负载；任意工具/native内部链及原始思维不在范围|
|console.debug.03 上下文占用|Chat/Run中的ContextMeter沿最新实际请求与预算，不用静态配置假估占用|现有计量unit/原主线由父组合；页面空态明确未知|provider隐藏输入/媒体精确token未知，不等于100%分配|
|console.debug.04 Token/耗时|草稿metrics读取实际usage/elapsed，真实Run diagnostics明确未知与来源；费用不填0|新窄屏诊断显示“成本未知”；旧统计/草稿执行回归|真实费用与provider计量需外部权威来源，不扩大本批|
|console.debug.05 显式固化|Chat和DraftDebug按当前源/账本收口状态提供固化链接/私有例子，下一页重验|原主线/草稿固化专项继续父组合；新确认Escape不产生固化或写请求|有限公开单源与合成交互/写scope；多轮混合/通用golden另立合同|
|console.runs.01 运行列表|Runs真实状态/Agent/主体筛选、mode/elapsed、当前页统计；未读/失败/空态明确|旧r2-run-console的真实筛选；新撤权用例清空当前诊断|只当前页窗口，非全量成功率；费用未知|
|console.runs.02 状态机图|七状态/14合法转移SVG和可访问文字，实际inspector.state_path高亮；不全历史提示|新窄屏/撤权用例；原run-inspector单元与真实UI由父组合|不以当前快照补猜缺失路径，不声称原生checkpoint|
|console.runs.03 事件表|seq/type/幂等或回执键/时间/payload可展开；增量与完整读取明确区分|新撤权后事件/图/检查点全部移除；旧完整读取与事件专项|受限授权可有序号缺口，不能伪称日志丢失或全量统计|
|console.runs.04 Checkpoint|服务端restorable控制按钮，只允许当前发起人working末序号，恢复显式确认与未知锁|本批表格变为可聚焦局部滚动；新窄屏键盘ArrowRight、历史restorable=false禁用；旧恢复权限/未知回执由父组合|不回退历史写；任意模型原生会话checkpoint未支持|
|console.runs.05 故障演练|Run页只展示当前接管证据与跳转到实际RecoveryDrill页面，明确“本次读取没有杀节点”|旧演练真实进程证据作为历史事实，父可复核入口可达；本批未重复杀节点|只已验本机工具结果落账后的故障窗口；异节点大工件/任意物理停止外依赖|
|console.runs.06 异步/定时|Runs定时明确版本/时区，默认不自动执行；有限内存JWT授权、本人ACK、UNKNOWN只读核对|原r2-run-console预览零写/时区校验及本机定时专项由父组合|生产无人值守持久调度/重启凭据不在当前范围|

## 本批最小修复

1. DraftDebug.vue长页面底部的写前确认原为role=alert，键盘打开后没有焦点移入或返回路径。现为有名称的alertdialog与tabindex=-1，打开后焦点移至确认面板；Escape和取消均只关闭当前确认并返回原触发按钮，busy时禁止关闭。确认仍是显式按钮，未自动提交。未改变登记/执行/ACK/未知请求语义。
2. Runs.vue检查点表原没有独立的横向滚动容器，窄屏长时间戳/恢复说明可能挤出主内容。现使用既有table-scroll并具备可聚焦tabindex和可读名称，键盘可横向查看。未改变checkpoint资格/恢复接口或当前写锁。

## 定向验证与交接

- vue-tsc --noEmit通过，日志/tmp/r2-console-exit-b-types.log。
- draft-debug、run-inspector、run-readback单元组合30项通过，日志/tmp/r2-console-exit-b-unit.log。
- 新增apps/console-web/tests/browser/r2-console-exit-debug-runs.test.mjs：3条HTTP替身页面合同（键盘确认/取消零写、390px检查点局部滚动及恢复禁用、撤权清空旧诊断），node --check通过。若设置R2_CONSOLE_EXIT_EVIDENCE，截图写draft-confirm-keyboard.png、run-checkpoints-narrow.png。
- 所持文件git diff --check通过。未启动浏览器/服务、未自行提交推送。

父集中建议运行：新3条＋旧r2-draft-debug-ui.test.mjs＋r2-run-console.test.mjs，以及既有正式主线。新页面合同不证明真实后端权限或执行成功；39项完整视觉结论仍需父按统一截图/多角色/宽窄屏记录，不用本表或3条合同代替11项全量完成。
