# 第1批：selected工具完整生命周期链三路计划（2026-11-11）

用户确认按推荐顺序执行：P0 selected完整链 → P1表单侧typed RAG → P2全组合异常矩阵。本文件为P0批计划。执行人：接任主agent B＋最多3子agent（B1产品/B2服务端准入/B3独立判据），父独占共享入口/迁移/SDK/全局账本/最终集成，文件唯一作者，模型与真实产品验收单lane。

## 1. 问题定义与既有基线

目标链：Builder三态配置中 **selected**（精确工具引用）从"配置+只读观察"补全为真实闭环——**保存→执行准入（真实授权校验）→真实工具执行→固化/新回归→质量报告→审批→发布**，含必要阴性（撤权403/Schema漂移409/CAS/unknown）。

既有可复用（不重开发）：
- 三态配置持久化与双入口等价（C04，`section48-ui-c04-owner-01`）
- 只读兼容观察API与"许可≠执行资格"分离（S48-01/02，`builder_tool_compatibility_v1.py` Console+Runtime）
- 真实工具执行→质量→发布闭环已验两类：只读合成ticket工具（r2-isolated-quality批）、合成写工具+新异人审批（r2-governed-replay批）
- 工具审批治理（Alice→Bob批准→补输入→同Run终态，r2-mainline批）

缺口（本批要接的线）：selected模式声明保存后，执行准入未接真实授权目录/PDP决策、未接真实broker执行、未接既有固化/回归/报告/审批/发布闸门；文本profile对selected执行资格显式unsupported。

## 2. 三路分工与文件认领

| 路 | 首切片（判据冻结期内） | 唯一文件认领（新增/修改） | 验收出口 |
|---|---|---|---|
| B3 独立判据 | 先冻结本批判据（复用S48-C02风格）：selected准入/执行/质量/审批/发布正向+四阴性，未消费场景 | `docs/status/selected-full-chain-criteria-b3-20261111.{md,json}` | 判据/证据分类/文件认领冻结，父确认 |
| B2 服务端准入与执行 | 源级摸清：selected保存→准入检查→broker执行的现有接线点；对照isolated-quality/governed-replay两批已验执行链的接入方式 | `services/console-api/src/console_api/builder_execution_preflight_v1.py`（改）、`services/runtime/src/runtime/execution/`（新`selected_admission_v1.py`）、对应tests | 真实服务端准入：授权目录+PDP fresh读、许可与资格判定、拒绝无副作用；真实broker执行接通 |
| B1 产品双入口 | 页面流映射：表单selected配置→执行入口→Run证据→质量→审批→发布各页现状与缺口 | `apps/console-web/src/views/AgentBuilder.vue`（工具段）、`apps/console-web/src/components/`（selected执行/证据卡）、browser tests | 双入口可完成selected配置→触发执行→查看真实证据→走完审批发布，无DB/脚本代办 |

父（B主agent）：共享路由/main接线、迁移（如需）、SDK/类型、section48 tools fixture扩展、全局账本、最终单lane集成验收与新候选。

## 3. 执行顺序与纪律

1. **B3先冻结判据**（本日）；B1/B2并行做只读源级摸底切片，判据冻结前不改生产行为。
2. 判据冻结后B1/B2实现，作者定向验证→非作者交叉审→父单lane真实产品验收（section48 tools fixture profile或等价自有fixture，新对象新场景，先冻结输入/oracle再执行）。
3. 任何新写子Run遵循新异人审批；unknown不重发；质量阈值不降；旧已验对象/证据不动。
4. 本批会产生代码变更：完成后按冻结规则形成**候选13**并重验受影响验收（HB06复现口径）。
5. 边界：仅本地合成（锁定本地模型/合成工具），不真实业务/付费/生产/通知/提交推送；模型lane单lane；automation保持PAUSED。

## 4. 完成出口

- 同对象selected工具在产品页面完成：保存（三态卡selected）→准入通过/拒绝出口→真实执行（Run事件含工具调用证据）→固化冻结→新回归→匹配报告→异人审批→发布/灰度，全程产品页面操作
- 四阴性在selected链上有真实出口：撤权403、Schema漂移409、CAS陈旧revision 409、unknown显式恢复（不假成功）
- B3独立判定通过或明确未达项；候选13工程复现（冷迁移/类型/构建/漂移0）
- 周账本登记本批任务（不覆盖既有ID）；WK04完整生命周期口径按实际证据升级，不批量改26项
