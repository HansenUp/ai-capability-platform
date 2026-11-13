# selected工具完整生命周期链独立判据冻结（B3，2026-11-11）

状态：FROZEN_UNISSUED。权威内容以同名JSON为准；本文件为摘要。计划：docs/design/selected-full-chain-three-agent-plan-20261111.md。本批不改生产代码/账本/服务。

## 判据组（8组，均frozen_unissued）

| ID | 判据（可证伪核心） | 证据分档 |
|---|---|---|
| C-SEL-01 | 新对象三态卡selected人工确认保存：真实SQLite config.tools精确列表、GET四字段/revision等值、双入口同revision一致、保存零副作用 | 产品页面＋SQLite/HTTP |
| C-SEL-02 | 执行准入=服务端fresh /capabilities+/authz/check（仅allow放行）且先于派发；许可(verified_current_read)≠执行资格，观察回执四布尔保持false；旧preflight纯helper不得入授权路径；拒绝有产品出口无副作用 | SQLite/HTTP＋产品页面＋工程 |
| C-SEL-03 | 真实ToolBroker执行：Run事件含tool call/result与摘要，主体/工具名精确绑定，无未声明注入；native至少1条只读链，工程分档不冒native | 产品页面(native)＋SQLite/HTTP＋工程 |
| C-SEL-04 | 固化冻结绑定原Run不可变→新子Run真实重执行（非复制结果）→匹配报告逐用例、pending不展示复制来源、unknown/failed不被平均稀释 | 产品页面＋SQLite/HTTP |
| C-SEL-05 | 写工具每新子Run新异人审批（源/子Run与operation均不同）；只读链仍须质量+当前权限重验才发布；撤权/deny/参数变更不得发布；发布/灰度/回滚产品页完成 | 产品页面＋SQLite/HTTP |
| C-SEL-06 | 撤权后fresh 403且无成功action/Run/事件/覆盖保存，对象保留；已冻结证据仅ACK元信息；历史执行按执行时有效性评价 | SQLite/HTTP＋产品页面 |
| C-SEL-07 | Schema漂移409与CAS陈旧revision 409均真实拒绝，不静默换Schema/覆盖revision；拒绝后四字段/revision保留，需重新确认 | SQLite/HTTP＋产品页面＋工程 |
| C-SEL-08 | unknown回执含execution_kind/dispatch_state/continuation_available，DB状态一致；仅GET核对/显式取消/合同恢复，不重发不假成功；恢复走真实CAS/租约 | SQLite/HTTP＋产品页面 |

每组含criteria/evidence_categories三分档/reuse_boundary/frozen_input（新对象、工具列表、输入集、oracle先冻结再执行）/attempts，详见JSON。

## scope边界

- 仅本地合成工具（只读ticket.get/search；写仅ticket.close_batch类）与锁定本地模型，父单模型lane；不新增模型下载。
- selected观察现限READ_TOOLS；写工具是否入selected执行链由B2摸底后冻结，本判据不预设扩大。
- 硬边界：selected执行资格不因只读许可（verified_current_read/观察allow行/compatibility回执）通过。
- 不扩真实业务/远端/付费/生产/通知/提交推送；不冒称完整R2/26项/WK04全量。

## reuse边界要点

S48-01/02/C04观察、isolated-quality、governed-replay、r2-mainline审批证据均只作实现基线/历史对照；01-08须同对象新证，旧对象/失败不重跑凑通过。

## B2摸底须回答的关键接线点

1. 准入check调用位置：preflight现无生产调用方；selected_admission_v1准入点在保存确认/Run创建/Runtime派发前哪层，fresh语义与403/409归属随之不同。
2. fresh数据源：是否复用compatibility的gateway /capabilities＋/authz/check及目录/决策双读防漂移。
3. broker执行入口：assemble discover_core_tools(config.tools)+toolbroker handle_tool/_decide是否直承selected；LOCAL_TEXT_REQUIRES_EXPLICIT_NO_TOOLS在执行层何处为selected放行。
4. 审批operation类型：写工具复用db.ToolOperation（run/call/status/idempotency）+异人审批流还是新类型；只读PDP allow是否免审批直执行。
5. 质量scope/policy：quality_replay/governed_profile(local-governed-replay-v1)可否承载selected回归或需新scope名。
6. 固化入口：未发布草稿冻结与已保存AgentVersion selected执行固化API异同。
7. 发布闸门：发布时是否对selected准入fresh重验（撤权403 at publish）。
8. revision绑定：console_binding.revision/session_revision与CAS在保存→准入→执行间如何传递防漂移。

依赖：B1页面缺口摸底、root fixture扩展/共享接线/单lane集成验收与候选13。
