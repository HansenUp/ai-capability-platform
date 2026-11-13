# C：发布与审批9项本地准出核对（2026-11-07）

范围：console.release.01–05、console.approval.01–04共9项。已阅读AGENTS、最新PROJECT_STATUS/project-state、implementation-plan第25–27节及acceptance-matrix，并核对归档HTML中的Console发布/Run审批模块要求和prototype-registry。审批实际由Chat.vue承载；唯一作者为B，本任务不另建审批页、不修改Chat。

本报告是作者实现与定向检查结果；浏览器/截图由父统一执行，未以静态源码或旧证据宣布本批视觉全验通过。不改全局181编号、Console39状态或质量门槛。

## 9项准出与保留边界

|条目|本地已具备的业务出口|本批核对/改动与验收出口|保留边界|
|---|---|---|---|
|console.release.01 质量安全闸|显式机器检查、真实只读质量重算、服务器发布时重新核验；缺证据与unknown不授资格|源码核对结构/质量分离；新页面blocked证据禁放量，旧机器清单/主线测试由父组合|通用语义规范/红线评分、生产Langfuse仍非本地保证|
|console.release.02 快照与diff|选择实际授权同Agent版本、完整配置差异、草稿/发布双区；未知保存经精确读回及CAS基线恢复|版本列表与差异表补命名可聚焦横滚区域；1440/390键盘可达、长内容局部横滚，读操作不写入|不从未保存输入推断服务器版本，不声称跨服务回滚；完整语义diff非本批新增|
|console.release.03 灰度|0–100整数/白名单意向、显式检查确认、服务端最终许可；0%候选不等质量通过|保留原滑杆/输入、blocked当前证据使正比例放量禁用；未增加隐式写动作|正式流量分布/生产供应商效果未验|
|console.release.04 回滚|显示对象/影响参数，显式确认，Esc取消；跨服务409继续未知收口规则|新页面验证确认区获得焦点、Esc回到触发按钮且零写；原真实回滚主线父组合|不承诺外部请求已物理停止或历史效果撤销|
|console.release.05 回归结果联动|权威当前版本/引用只读核验，失败补证、不可核验不补零；实际发布重验|评测对照与样本明细表补独立横滚/命名键盘区域；新页面4表1440/390验证、blocked禁止确认放量|多轮/多工具组合、通用DLP/golden和一般语义仍保留|
|console.approval.01 队列/倒计时|当前签名主体受限队列、分页和持久deadline；读取不触发审批|新页面验证队列空态与宽窄屏、零写；既有到期/队列专项父集中复验|本地显式deadline，不承诺生产SLA或后台定时终结|
|console.approval.02 影响预演|支持dry-run工具的持久预演绑定call/参数指纹，计数/截断可见，不从入参猜影响|源码核对Chat+approval-evidence现有绑定；不修改共享Chat；原预演与实际审批链父组合|任意真实工具/不支持dry-run时继续未知|
|console.approval.03 通过/驳回/超时|原Run事件与幂等执行、异人批准/拒绝、显式过期收口；未知写保留锁|原审批确认/到期未知回读已有专项，父集中执行；新页面未产生approve/reject写操作|生产物理停止、任意供应商后续副作用非本批证明|
|console.approval.04 历史审计|本人/管理员有限投影与分页；当前权限变化清旧数据|新页面history读取403清掉旧私密历史，不冒充空成功、不回显后台私密正文；截图1440/390|不声称全域无限历史、正式审计留存SLA|

## 实施差异

仅修改apps/console-web/src/views/AgentLifecycle.vue：

- 发布版本列表、版本差异表原有横滚容器增加role=region、tabindex=0及独立可访问名称。
- 评测结果并排对照和样本明细原为直接table，增加相同的独立局部横滚容器与可访问名称，避免长引用/原因挤出窄屏。
- 增加容器focus-visible轮廓，保持原按钮焦点/Escape逻辑。

没有变更请求体、权限、CAS、unknown恢复、服务质量、异人审批、灰度/回滚状态机或发布409语义。未修改共享CSS/组件/后端。

## 验证及父集中入口

新增apps/console-web/tests/browser/r2-console-exit-release-approval.test.mjs共5条HTTP页面契约：4表1440/390键盘/局部滚动、回滚Esc零写、未通过证据禁放量、发布读取撤权清快照、审批队列/历史宽窄屏和撤权。它们不代表真实后端业务完成；父应与原r2-mainline-ui、r2-governed-replay-mainline-ui、r2-console-closeout-c、r2-console-approval-closeout组合，业务/HTTP契约分别记录。

截图使用R2_CONSOLE_EXIT_SHOTS，由父指定本批独立目录；新脚本不写历史默认目录。作者未启动浏览器或服务，因此没有截图/页面通过结论。

作者已执行node --check新页面脚本；vue-tsc --noEmit通过。纯函数定向与最终类型日志为/tmp/r2-console-exit-c-unit.log、/tmp/r2-console-exit-c-types-final.log，最终计数由作者消息及父集中报告记录，不与其他交叠范围相加。未提交推送。
