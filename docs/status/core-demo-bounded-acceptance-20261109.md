# 本地表单与对话建Agent双链有界验收（2026-11-09）

## 当前结论

本周可演示目标取得一个真实闭环基线：表单与全新自然语言C05均完成保存→真实本地模型Run→显式固化/冻结→新的回归子Run→合格报告→人工10%→0%。最终为published/0%，未接真实业务、付费模型、生产或正式通知，无提交推送。

这是本地合成、显式字段/有限语法、独立生成文本Agent的单场景通过。不是通用自由自然语言准入、事实/NLI正确性、完整Builder全部能力或R2/平台整体完成。政策保持原本合成环境门槛；没有提高断言上限、修改原判据、补写答案、重试已消费失败凑通过。

## 主线证据

| 路径 | 实际进度与出口 | 证据 |
|---|---|---|
| 表单 | 本地Qwen0.5B真实保存/Run/新回归1/1，合格报告人工10→0 | `docs/evidence/product-mainline-c-20261109/form-local-c01-bounded-final-audit-safe.json` |
| 对话规划 | managed-builder-v21 / staged-decision-v5，唯一C05 START、5次native、4个真实工具，完整四字段与独立冻结判据精确一致 | `docs/evidence/product-mainline-c-20261109/builder-text-c05-v21-original/independent-safe-proposal-audit.json` |
| 人工保存 | 原pending Action 7fa2200659b848ab83bb93a07ce769bd，页面确认一次，Console draft revision1 | `docs/evidence/product-mainline-c-20261109/builder-text-c05-save-first/save-live.json` |
| 真实调试 | 原target `agent-b2533994631c7261c702463858400979@1`；Run `run_363ba3e7a65e437aa323`，76输入/4输出/cache0，独立原答案精确匹配；prepare/execute/ACK各一次 | `docs/evidence/product-mainline-c-20261109/builder-text-c05-debug-first/debug-live.json` |
| 固化与新回归 | capture `cee8cec0-db2a-4ef1-ae75-487a7a2f735c`；dataset `2ba06f98-8d9d-40b3-801e-1e2baea14425` frozen；reg `d911ed57-d865-41a7-b8cb-f65e655e6599`；全新child `run_45b401cfdf9646bc9d90`，fresh/76输入4输出/cache0/1of1 | `docs/evidence/core-demo-integration-20261109/c05-parent-terminal-review-before-report.json` |
| 报告与发布 | 同report `quality:d911ed57-d865-41a7-b8cb-f65e655e6599` eligible，当前策略重算passed，页面人工PUT10一次→PUT0一次，末态published/0%且配置未变 | `docs/evidence/product-mainline-c-20261109/builder-text-c05-quality-report-release-first/C05-original-quality-report-release-safe.json` |
| 父统一末态 | 当前完整报告及目标配置再次权威读取，full4 digest `1ac5dfe771a090d636b90ad46e287111cb9618a3f8d3fe8de3a332f21cda8ab8`，558生产源零漂移 | `docs/evidence/product-mainline-c-20261109/builder-text-c05-final-authoritative-readback/parent-final-safe-readback.json` |

质量范围固定为 `local-standalone-generation-reference-v1`，只证明本地独立生成参考一致性，不冒称事实忠实度。合成环境既有min_items=1/min_pass_rate=1由现有只读GET确认；capture前独立预期policy的canonical digest `13e2a4b24398a5de941030a414523ec7c26407d50fb16d131403d3d606eeec3b` 与真实Runtime回归绑定/报告精确相等。实际保存先是Console draft；publish0才形成正式Runtime候选，未将detached值对象冒充已发布版本。

## 本批实现与集成

- 新建表单显式tools=[]；旧省略仍继承默认工具。none/inherit/selected严格区分，质量不兼容原因与同对象配置/调试修复入口一致；未偷偷清理重复或残留配置。
- Builder分阶段真实Runtime AgentVersion/Run/runner/ToolBroker循环，联合约束执行方式、完整原文字面人设与typed配置引用，实际发现当前授权模板后才编译；歧义保留澄清。
- 首步仅允许读取当前owned baseline，正确候选后仅finish该摘要；读后真实拒绝仍保留。双语提示区分否定副作用限制与实际敏感操作。复用不可变compiler4/wire4，新native5身份明确绑定。
- 受管只读工具异常不再遗留working，新增同原Run失败/取消的显式当前人类核对与CAS收口；长规划期间原Run停止入口可用。恢复端实际ASGI及mounted HTTP mock分开计证，不把mock叫native闭环。
- V21固定2140文件、558生产源：845Python/93Node、331候选来源模块、双冷迁移及SDK/Console/Portal类型构建通过；源码逃逸、native尝试、验证时源码漂移均0，候选临时资源移除。正式业务步骤全部真实UI，不由夹具代办。

固定候选：`docs/evidence/core-demo-integration-20261109/v21-fixed-candidate1/candidate-reproduction.json`。浏览器后段驱动独立冻结，未冒称包含于软件源码归档；实际C05原始执行收据单列。测试套件只增加验证时间配额容纳新版本，产品6144上下文/512输出/8调用/native300秒/wall1800秒均未改。

## 原失败与证据限度

C01执行/生成字段冲突、C02整条需求误选人设、C03错选chat并丢配置、C04首轮UNSUPPORTED_SENSITIVE_ACTION误拒全部保留；C05为先冻结的新独立场景，旧案例未重跑换成通过。旧C11重复回答/unknown/0%与C07未完成读取事实保持，旧NO_GO不覆盖。

原报告UI响应保留原字节摘要；父补存的是明确标注的末态权威重新读取对象，不假称原始响应。父末态诊断曾用不存在的单版本GET，原只读失败保留，改用文档GET /agents筛原对象，无业务重试。可选末态视觉取景失败（清空禁用输入框超时），不计新增视觉通过；原有181条原型和其他视觉/生产差异不改写。

自动审批曾拒绝“在校验进程镜像1/100%环境变量”的命令，未执行。改为现有服务GET只读实际门槛、当前实际保存配置/资产规则的独立预期，再严格匹配真实Runtime policy摘要；未设置质量环境变量或修改运行门槛。不能借此推广为生产默认30项策略已完成。

## 收尾与下一批

自有V21服务、模型及临时身份凭据已清理；`ai-8-agent`保持PAUSED，没有新自动化、没有提交推送。完整源Run/子Run、目标版本、capture/dataset/regression及相关审计的限定范围原始记录已归档；不保存凭据表或全库。

下一批按 `docs/design/core-demo-next-three-agent-plan-20261109.md`：A对话工具配置及正式质量一致性，B必要澄清/多轮原文字面来源，C独立新场景与真实异常UI出口，父统一共享接线/单模型lane/每日验收。继续仅R0–R2本地合成，不扩完整R3–R9。
