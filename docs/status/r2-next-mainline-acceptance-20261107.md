# R2后续主线五任务集中验收（2026-11-07）

本批范围：当前R2配置保存、正式质量证据及发布异常出口。五个子Agent三槽滚动完成A主线盘点、B Runtime、C Console、D产品前端、E独立审查；父负责共享API、集中集成及固定候选。本批不代表R2整体完成，不扩完整多轮/多工具、R3–R9或对话Builder实现。

## 用户链路与修复

1. 配置/保存：两个已打开编辑页顺序保存会静默覆盖。Console返回revision并接受严格expected_revision；0只创建，正数必须匹配读取基线，冲突409无覆盖。Builder和高级生命周期编辑提交基线，资源挂载保存读取真实响应revision；冲突保留输入并提供显式重读。基线绑定用户/角色/租户与目标，身份切换清空。
2. 并发首次创建：两请求都读不到目标时，后提交曾唯一约束500；仅创建分支捕获提交完整性异常、回滚、确认同租户目标已存在后409。更新分支无关完整性错误原样保留。独审验证拒绝事务无孤立Agent/归属/审计，跨租户及已发布不可变仍生效。
3. 质量读取/发布：上游非法JSON/非对象及非字符串scope曾500；现在分别unavailable/blocked，不泄漏部分统计或授予发布。
4. 正式来源：冻结后原始RunInput指纹损坏仍可能得到eligible；现在重验既有message_hash，阻断报告与旧报告引用放量，恢复有效账本后正常。
5. 当前实际产品链：真实页面创建→草稿调试→0%候选→正式Run→固化/冻结/实际回归→formal放量→双版本/回滚审计；另验异人审批恢复、交互回归、合成写新审批回归及发布。新增双页冲突→保留编辑→显式重读→再次保存真实通过。

expected_revision省略保留旧API行为，旧客户端/无revision旧响应不获得CAS保护；本批升级服务与产品入口具备该保护。CAS防覆盖不是通用请求幂等回执或未知结果自动恢复，未知写仍沿原有只读核对与锁定。

## 集中验证

|范围|结果与证据|
|---|---|
|Console受影响组合|101 passed，1既有弃用warning；console-targeted-final2.log|
|Runtime作者及父定向|20 passed，1既有warning；runtime-targeted-final2.log|
|真实UI|5条通过：原主线/审批2、受控交互/写2、新双页CAS1；ui-combined.log及ui-cas-final.log（分别计最终有效用例）|
|页面HTTP契约|5条通过：原Builder读取/切页3、跨身份2；同上两份UI日志，非真实后端业务验收|
|前端定向|45通过＋挂载CAS专项1通过；web-targeted.log、mounted-cas.log|
|类型与静态|vue-tsc通过；改动Python Ruff、UTF8/NUL/AST和git diff --check最终检查见acceptance.json|
|固定候选|PASS：48项通过、来源逃逸0、冻结后漂移0，双服务冷启动及SDK/Console/Portal类型/构建通过；candidate-reproduction.json。不冒称历史86文件完整核心套件|
|清理|本次三个自有端口全部关闭、fixture元数据删除；cleanup.json。保留现有4模型，不提交推送|

上述测试范围有重叠，不相加为总覆盖率。初次新UI脚本在步骤4读取隐藏字段失败，改为点击步骤1后断言；初次Runtime来源测试及旧交互测试重复/resume与/input自动续跑竞态，修为只读观察同Run完成并保留输入/工具/终态事件断言，质量child安全continue未改。C新增测试未恢复transport影响后续用例，已用MonkeyPatch上下文恢复。所有初次失败日志保留，未靠放宽产品规则通过。

固定候选首轮47通过/1旧交互测试竞态失败；第二轮48通过，但自定义复现脚本将macOS /var与/private/var路径当作不同来源导致构建审计失败。脚本对临时根目录resolve后重新冻结完整定向候选；初次/第二次记录分别保留initial-/second-前缀。

证据归属更正：父首次组合回归漏设R2_GOVERNED_REPLAY_EVIDENCE，使10个截图/JSON写入上批默认目录；已复制本批governed-replay-ui，并在两处写明evidence-attribution-correction.json。被覆盖根目录文件不再是2026-11-06原始证据，无法还原；旧acceptance/日志及independent-h未改。后续历史复核须遵此说明，不把本批材料作上批原始证据。

## 剩余范围与下一步

Console39仍16有界/23部分、原型181编号保持；普通客户端兼容路径未强制revision；多轮/多工具组合质量、通用语义/golden、真实provider/native、组织/连接器/异节点工件及生产留存仍未完成。后续继续按同一用户主线复核Console剩余功能/异常出口，受控组合须先明确来源和新审批契约；不能以局部缺陷修复直接宣布R2收口。

对话式Builder继续按implementation-plan第25节：R2基础主线收口后进入B0契约/模型验证，再B1–B3。当前CAS及共享校验复用方向已为该需求补基础，但没有创建内置Builder Agent。
