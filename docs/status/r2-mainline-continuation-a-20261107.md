# A：R2剩余主线阻断与验收出口（2026-11-07）

范围：静态源码、最新全局状态、实施计划第14–26节、原型基线说明/registry及Console39清单核对。未启动服务、未运行浏览器、未修改生产代码；本报告是分工和验收输入，不是本批通过证据。上批CAS与质量异常修复视为已交付事实，不重复当新缺口。

## 本批应先消除的两个本地阻断

**P1：草稿保存未知结果缺少安全的页内恢复。** AgentBuilder.vue 的save()在网络/非确定结果后设置uncertain并只保存目标ID；reconcile()仅查询版本是否存在，未保留原始提交快照做内容对比。reloadSaved()在uncertain时直接return，页内没有明确的“采用已核对服务端草稿并结束此次未知操作”。现有普通`<a>`可离页重开（不是完全无出口），但需放弃当前编辑、没有原提交与服务端差异证据；不能把“版本存在”解释为原写成功。高级生命周期已有通用读回/结束操作，但关闭未知保存未采用读回行的revision和内容，下一次保存仍可能使用旧基线。

最小交付：保存原提交快照与用户/租户/目标绑定；只读读取匹配行，严格解析并展示同一/不同/不可见；显式采用当前服务端草稿作为新编辑基线，更新revision，结束当前未知锁；不同内容先展示差异并确认放弃或另存，本地编辑不可静默丢弃。读取失败、撤权、不匹配目标或版本缺失继续未知，禁止自动重投。采用当前状态不等于证明原请求历史成功或只执行一次。复用现有配置字段，不新建重复发布状态机。

**P1：无写子Run的质量回归没有可达取消入口。** QualityWorkbench.vue 只通过GovernedQualityChildren.vue暴露cancel；后者先将rows过滤为execution_kind==='write'，整个section又受`v-if="rows.length"`控制。因此纯文本、只读工具、交互回归，以及尚未建立child的UNKNOWN/EXECUTING都不显示取消按钮。后端quality_regressions.py的创建路径同时阻止同主体Agent存在EXECUTING/UNKNOWN/CANCEL_REQUESTED时启动新回归，提示必须只读恢复或取消，造成页面恢复链断点。

后端已存在POST /v1/quality/regressions/{id}/cancel，能够逐子Run取消并保留CANCEL_REQUESTED/STOPPED_PARTIAL等真实结果；不是“取消API未实现”。最小交付是把通用回归取消放到不受write rows限制的页面层，或拆通用取消和写审批卡片，保留显式确认及原请求核对，不能因为取消请求获200就当全批无效果或质量通过。

## 按用户操作顺序的验收出口

|用户操作|当前可用事实|本批阻断/保留范围|本批最小验收出口|
|---|---|---|---|
|列表新建→四步配置→保存|授权保存、挂载校验、读取基线CAS与冲突提示已交付|保存响应丢失后页内未知对账不完整|精确提交快照保留；对账同一/不同/缺失/撤权逐支路；显式采用后继续保存，原请求从未重投|
|高级生命周期编辑|身份切换CAS基线清空已交付，已有通用unknown操作|结束未知保存未把权威读回行同步成编辑基线|结束操作前核对目标/内容，更新读取revision及编辑字段，后续保存正常；不把旧输入当当前快照|
|授权目录与草稿隔离调试|工具/Skill/资源固定引用与真实草稿Run已有|本地合成资源及受限组合；新provider不是本批必需|保存恢复后调试读取当前服务端快照，未保存编辑不当实际配置|
|完成Run→显式固化冻结|来源重验、输入指纹、服务端发布闸门已交付|多轮/多工具/附件混合不是原有scope默认可支持|不降低来源和授权保护，unsupported/unknown仍拒绝；新契约另列|
|实际回归→等待/恢复/取消|写回归有新异人审批、继续和取消API|无写child的UNKNOWN/EXECUTING页面无法取消|空child/只读/交互回归均显示通用取消；显式确认后权威状态可读；撤权拒绝、已执行部分保留|
|质量报告→发布/灰度/回滚|真实UI有界闭环及坏报告失败关闭已验|不能以取消或当前状态匹配授予质量资格|恢复后的目标和质量引用重验；取消/unknown报告不能放量；正常链仍可发布回滚|
|运行/审批/审计|真实Run状态、事件、last checkpoint恢复、新审批和审计已有|生产工件/组织/调度与广泛原生checkpoint仍外依赖|本批两条异常恢复从产品UI完成，日志记录真实结果；已发生效果不称回滚/未执行|

## Console39项剩余边界分类

分类口径：M=本批必须补的当前本地操作出口；B=已支持路径的有界差异/后续本地完善，不应靠不断加算法替代本批恢复出口；E=真实供应商、组织、基础设施或其他产品域依赖。一个条目可同时含多类，编号保持且不以本报告改变完成状态。以下覆盖原矩阵全部39编号。

|条目|分类|当前剩余边界及本批关系|
|---|---|---|
|console.agents.01|B/E|列表趋势/错误率/更新时间缺真实聚合，批次逐项而非原子；不阻断当前创建发布恢复|
|console.agents.02|B|提示词/红线和有限Schema已可配置，非通用模型语义保证|
|console.agents.03|E|知识/数据合成源，完整生产连接器留R3|
|console.agents.04|E|版本pin已支持，厂商部署证明/完整漂移治理依赖模型网关|
|console.agents.05|E|范围ACL可用，正式IdP组织树及同步缺失|
|console.agents.06|B/E|独立Token预算不等原型百分比分配；物理provider并发/MySQL竞争/生产超时未验|
|console.agents.07|M/B|草稿/发布并排及diff已有，未知保存的服务端基线采用是本批必补|
|console.builder.01|M/E|四步真实保存可用，未知提交恢复本批补；完整组织树外依赖|
|console.builder.02|B|模板/红线/Schema有限子集已有，原生内部循环不支持则拒绝|
|console.builder.03|B/E|配置预算不伪造实际占用，真实Run计量已有；完整连接器外依赖|
|console.builder.04|B/E|发布意向需进入发布页显式执行；完整组织树依赖IdP，非静默授予|
|console.builder.05|M/B|校验/扩展保留已有；本批未知提交快照对比与安全继续编辑必补|
|console.debug.01|B|严格Schema先缓冲验证再交付，非不受控实时输出|
|console.debug.02|B/E|已有授权工具事件；任意工具/native能力与thinking披露非默认承诺|
|console.debug.03|B/E|实际分区已有，隐藏/媒体/provider精确计量仍未知|
|console.debug.04|E|逻辑估算/实际Usage已区分，可信费用仍缺真实计费来源|
|console.debug.05|M/B/E|现有scope可固化；本批补回归异常取消操作链，多轮混合另立契约|
|console.release.01|B/E|机器清单与formal质量已用；通用语义红线/真实生产门槛未完|
|console.release.02|M/B|CAS与版本diff已有；恢复时必须采用权威内容/revision，不推断跨服务回滚|
|console.release.03|B|0%白名单与灰度滑杆已实现，保持显式执行|
|console.release.04|B|回滚确认/影响说明已有；不补猜未见历史|
|console.release.05|M/B/E|报告联动已有；无写回归取消入口本批补，多来源广泛质量未完|
|console.runs.01|B/E|列表非全量Usage/成功率，费用来源不全，不应以空值假零|
|console.runs.02|B|七状态与真实路径已有，事件不全明示，不代替原生checkpoint|
|console.runs.03|B|授权事件日志/增量可用，不从不全诊断推全量统计|
|console.runs.04|B/E|只恢复当前最后checkpoint，不重执历史写；任意原生历史恢复未支持|
|console.runs.05|E|本地崩溃窗口已验，跨节点共享大工件和更多崩溃窗口未覆盖|
|console.runs.06|B/E|本机有限授权定时已有，生产持久无人值守调度未支持|
|console.approval.01|E|本地等待截止可读，生产SLA/调度未接|
|console.approval.02|B/E|支持dry-run工具可预演，任意工具影响未知不猜测|
|console.approval.03|B/E|批准/驳回/显式expire可用，未承诺后台自动超时任务|
|console.approval.04|E|已有限授权历史，生产留存SLA未承诺|
|console.audit-ops.01|B/E|同租户归属审计可用，跨域全量聚合未建设|
|console.audit-ops.02|B|已覆盖安全前后摘要，旧历史不能反推，非覆盖动作不冒充完整|
|console.audit-ops.03|E|当前授权页CSV可导出，非全量导出或生产自动留存|
|console.tenant.01|E|Agent数量配额可用，模型/Token/存储全资源计量未完|
|console.tenant.02|E|治理分组不改变真实IdP成员/令牌groups|
|console.tenant.03|E|Agent admins真实变更已有，Owner描述不等角色授予|
|console.tenant.04|B/E|逐项批次范围可用，不是跨Agent原子事务或IdP同步|

本批建议先完成M类两个恢复出口，并验证一条正常发布/回滚及异常分支不退化。B/E保留登记，不将它们混成需要本批自动实现的无限队列，也不能据此把R2整体改为完成。完整39视觉逐项验收仍独立欠账；本任务没有截图，不能声称视觉复核完成。

来源证据：apps/console-web/src/views/AgentBuilder.vue（unknownSaveTarget、save/reconcile/reloadSaved）；AgentLifecycle.vue（reconcileMutation/closeObservedMutation/saveDraft）；components/QualityWorkbench.vue（cancelGoverned及唯一事件绑定）；GovernedQualityChildren.vue（write rows过滤及外层v-if）；services/runtime/src/runtime/api/quality_regressions.py（active regression拒绝新建与cancel接口）。上述行号会随本批实现移动，以函数/状态名定位。

本任务只交付报告，无生产修改、测试通过数或临时进程。集中实现与实测结论由父Agent及最终验收报告记录。

## 本批授权扩展：通用取消入口实现

父Agent采纳P1后授权A唯一修改GovernedQualityChildren.vue与新页面专项；不修改草稿view或共享API。实现把通用取消区与write rows解耦：EXECUTING/UNKNOWN/CANCEL_REQUESTED/STOPPED_PARTIAL无写子Run仍提供明确取消及确认，写审批/续跑逻辑保留。取消继续emit父级QualityWorkbench既有事件，沿现有后端授权、未知pending锁、只读原请求核对及权威回执更新；不在前端预测终态或产生成功质量报告。

新增apps/console-web/tests/browser/r2-mainline-continuation-cancel.test.mjs，覆盖6个HTTP替身页面合同：三种无child状态、交互回归部分执行、丢取消响应恢复不重投及撤权。node --check通过，浏览器需父集中运行；不是后端真实取消验收证据。

作者定向验证：vue-tsc --noEmit通过；node --test apps/console-web/tests/quality-chain.test.mjs apps/console-web/tests/governed-replay.test.mjs共16通过；新增browser脚本node --check通过；所持文件git diff --check通过。浏览器尚未由本任务实际运行，6条新增合同及旧写审批4条交父集中执行。
