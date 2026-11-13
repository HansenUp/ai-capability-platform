# 语义建Agent与人工保存：本地文本整链有界验收

2026-11-10三路交付与统一集成通过。新独立R03完成：自然语言原文选择→严格来源解析→单独确认当前执行模板新增项→人工确认完整配置→真实保存→原本地Run→明确固化/冻结→新回归子Run→匹配合格报告→人工灰度10%到0%。这是一个本地公开合成文本场景，不是通用自然语言模型准入、完整受管Builder工具循环、事实/NLI质量或整体R2完成。

## 实际交付

- A：显式compact-v4。模型只选完整原文与JSON路径，服务器按事先冻结合同严格派生typed值和完整上下文；保留original wire、派生记录和lowering摘要，明确派生值不是模型直接输出。角色未决必须澄清，字符串封装的fields/selector不二次解析修补。
- B：真实持久语义会话、当前目录、单列模板新增项、人工意图确认、semantic witness及保存前完整来源/权限/typed SQL CAS。新v4和旧v3待确认提案均按原版本重验，不随默认版本漂移，不降级为无来源legacy提案。
- C：独立冻结原文、选择器和typed配置判据；新产品组件、实际失败逻辑取消、同对象分阶段真实UI验收及独立证据审查。
- 父：加载Git忽略的`.env.local`，Runtime v3/v4接口与有效配置预检、共享保存/页面接线、单推理通道、固定候选复现和最终清理。密钥不进入源码、报告、日志或候选归档。

当前文本执行器与RAG/工具等互斥配置明确要求澄清，保留用户原字段；不删配置以套入模板。远端27B只做本批语义规划，目标与回归使用既有锁定本地模型。向量/重排配置已保留，本批不把此前接口验证当远端RAG整链。

## 同对象实际证据

| 环节 | 事实 |
|---|---|
| 规划 | 远端真实请求1次，1941输入/469输出，完成工具调用；512上限不增加，原文/判据未改 |
| 来源与配置 | 选择器/角色独立核对；完整JSON严格派生，原typed配置、空值、数组、对象及扩展保留；执行模板另有人类明确确认 |
| 人工保存 | intent-confirm及实际save各1次，原草稿revision1，完整四项一致 |
| 目标 | `semantic-r03-1794274498206@1` |
| 原真实Run | `run_c865e65df82340bab2e9`，锁定本地fresh inference，原答案精确符合冻结判据，原ACK1次 |
| 新冻结数据集 | `152bb713-65bf-40a2-886d-038fc7ddeac4`，新capture/dataset/freeze各1次 |
| 新回归 | `b953d103-a35f-4a4e-a44a-8f989885e528`，新子Run `run_995beb0965b84ae3aa13`，完成且fresh inference |
| 新报告 | `quality:b953d103-a35f-4a4e-a44a-8f989885e528`；selected/verified/passed均1，publish_eligible=true |
| 发布末态 | 同报告人工10%→0%，同目标published/revision4/0%，完整四项配置保持 |

报告政策是`quality-exact-text-v1`、`local-standalone-generation-reference-v1`，min_items=1、min_pass_rate=1.0、unknown拒绝。仅当前合成单用例参考一致性，不冒事实正确、NLI或任意任务质量。没有提高断言上限、降低门槛、修答案或借旧报告批准。

独立最终审计：`docs/evidence/core-semantic-c-20261110/product-r03-quality-continuation-live/independent-complete-chain-audit-safe.json`，SHA `f5bfca906c8875b0dcf3d60a13688f6608fbeb711c45c4ef8fd04cefb660c4cc`。父另有最终权威GET：`docs/evidence/semantic-save-20261110/authoritative-final-read.json`。

## 固定候选软件验收

候选4归档SHA `1fd10dbf17880feaaa46294510bb5bbc2c9acab00ff13929abc66d0e4846a8f9`。1947文件，734生产源与实际验收候选一致、当前0漂移。隔离复现263项通过、1项既有Starlette弃用warning，222候选模块、0工作区源码逃逸；Runtime冷迁移0023、Console冷迁移0017_builder_capture_request，SDK/Console/Portal类型构建通过，抽取临时资源已删除。范围是本批及受影响来源/保存约束，不能累加历史测试或声称完整R2全套测试通过。

证据：`docs/evidence/semantic-save-20261110/candidate4/reproduction.json`及`final-software-summary.json`。新组件3项实际浏览器/受控HTTP测试通过，另有真实UI 1440/390截图及无横向溢出检查；Mock与真实业务证据分别计证。

## 保留的失败与恢复

- 旧S04角色误判等历史失败保留。R01在模型请求前被出站保护拒绝，实际模型0；已修夹具覆盖白名单问题，并增加启动前配置检查及启动后signed GET有效egress/合同/512预检，默认夹具不扩大出站。
- R02真实模型1次，4524输入、512输出、finish=length；fields还是字符串而非数组。原响应保留，未续写、截断、二次解析或重跑成功。R01/R02原页面显式逻辑取消均真实通过；只逻辑收口，不宣称物理停止。
- R03原规划/保存驱动在后续调试控件的精确标签处失败，未创建Run；补可访问名称后，用绑定原保存回执的新消费者对同对象首次Run通过，规划/意图/保存未重复。
- 首质量驱动等待过期文案失败，所有质量业务写入0；保留原FAIL后，以当前产品源码核对的新消费者首次完成同原Run的质量步骤。旧驱动没有改标PASS，原输入、判据、模型输出和答案均未改。
- 候选3隔离复现215通过、48个setup错误：纯传输/API测试误继承legacy demo布尔发布夹具，正式gate正确拒绝。仅给两个不使用DB/Run的测试模块显式局部fixture，保持RUNTIME_QUALITY_GATE=1；候选4同范围263通过，未修改生产门槛。

## 清理与后续

自有owner/子进程27853、27855、27867均退出；三个回环端口ECONNREFUSED，私有metadata、临时令牌及两类私有目录均删除，无Playwright测试浏览器遗留。用户要求的`.env.local`保留、权限0600、Git忽略；没有提交推送、真实业务、生产部署或正式通知。证据：`docs/evidence/semantic-save-20261110/final-owned-cleanup.json`。

本批未创建或启动自动化。后续优先真实必要澄清/多轮、工具权限变化与质量适用性、远端RAG的独立模型/索引绑定，再扩受管循环；见[后续三路](../design/semantic-mainline-next-20261110.md)。
