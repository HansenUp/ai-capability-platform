# Coding agent B 后续主线交接计划

日期：2026-11-11，Asia/Shanghai。工作区：`/Users/mahansen/Work/ai-platform/ai-capability-platform`。

本文件供新的 coding agent **B作为接任主agent**执行，不指此前子agent `/root/weekly_b`。本次仅完成交接规划与启动prompt，未启动新的B、后台任务或开发批。原用户授权继续有效；B先以工作区最新AGENTS.md及用户新指令校准，不能把历史“待评审”当作当前已授权主线的阻塞。

## 1. 承接目标与执行边界

优先完成本周已批准的M1–M4：表单/对话文本整链、最小真实受管Builder、既有本地单文档RAG、必要安全异常及固定候选可复现；完成WK14/15/16/17交付收口。先核实WK03/04/07/10/11/12/13仍未核销的部分，不能直接跳过它们宣布交付，也不能被完整R3–R9或生产外依赖无限阻塞已验本地主线。

目标用户链：创建Agent → 配置人设/模型/能力/权限 → 实际调试及证据 → 显式固化/冻结 → 新回归及匹配报告 → 人工质量发布/灰度 → 运行/审批/审计与真版本回滚。人工确认仍由产品流程完成，不替审批人批准。

- 仅本地合成开发/验收。可沿原授权使用指定 `http://112.49.20.157:8085` 做公开合成规划验证；不自动扩其他远端、真实业务、付费、生产、正式通知、提交或推送。
- 密钥仅启动环境/进程使用；不打印`.env.local`、token、Bearer、JWT或私钥，不入文档/日志/源码。模型权重保留`.local`，不入归档；原模型/参数/版本声明与质量阈值保持。
- 完整生命周期工具、selected工具完整执行→质量→审批→发布、远端RAG、通用自由NL及完整R3–R9继续后续，不抢占本周。只读许可通过绝不授权保存/执行/发布。
- 最多3子agent并行；共享入口/Contract/SDK/迁移/全局账本/最终集成归B主agent，每文件唯一作者。实际模型与真实产品验收按单lane协调。无并行工具时按相同依赖串行执行，不阻塞承接。
- automation保持PAUSED；不新开8小时窗口/heartbeat，不创建后台自动化。保留全部未提交改动与历史证据；禁止reset/clean/批量覆盖工作区。

## 2. 首次启动必须读取

按顺序阅读，优先最新结论，不通读并沿用历史每批的“下一步”：

1. 根`AGENTS.md`、`PROJECT_STATUS.md`、`docs/status/project-state.json`。
2. `docs/design/implementation-plan.md`第14、25、41及47–49节；`docs/design/README.md`、相关V1.2原型模块和`docs/design/acceptance-matrix.csv`。
3. `docs/design/weekly-builder-delivery-20261110.md`、唯一周账本`docs/status/weekly-builder-tasks-20261110.json`。
4. `docs/status/section48-integrated-acceptance-20261110.md`、`docs/status/section48-independent-final-review-c-20261110.{md,json}`。
5. `docs/status/weekly-builder-core-exit-20261110.md`、`weekly-builder-four-exits-20261110.md`、`weekly-builder-quality-recovery-20261110.md`；需要更早基础时读`r2-console-exit-acceptance-20261107.md`。
6. 候选12 `docs/evidence/weekly-builder-20261110/fixed-candidate-12/{manifest.json,inventory.json,report.json}`；C04 `section48-ui-c04-owner-01/{summary.json,case/live.json}`；文档变更旁证`section48-root/final-metadata-sidecar.json`（以上均在同一evidence根）。

再运行只读`git status`/相关diff，核已有进程/工具与依赖实际可用性；不要启动重复队伍/抢占已运行的模型lane。旧聊天的工具会话ID、临时目录及已清理fixture均不是新会话可继续使用的资源。只有当前权威就绪文件与原进程身份验证通过才可续接；禁止恢复已删除DB伪称同对象。

## 3. 当前可信基线

| 能力 | 已有实际出口 | 不可扩大的结论 |
|---|---|---|
| R0–R2本地基础 | 创建/配置/真实执行/固化/回归/发布/运行/审批/审计/回滚有界可用 | 非完整39原型/生产R2 |
| Q01文本表单 | 真实保存/本地target/新回归报告/人工10→0 | 非任意文本质量 |
| MT02对话/多轮 | 必要澄清/create/update/保留原字段/人工保存/target/正式质量及灰度 | 有受控浏览器收尾，不称无人干预或通用NL |
| 最小受管Builder | 真实AgentVersion、Run、runner、ToolBroker、原Action与人工结果关联新child已验 | 不能退回描述为仅helper；也不称全生命周期均由模型执行或同terminal Run续跑 |
| RB01真版本回滚 | 同Agent两个版本各自质量/发布后真实rollback及审计 | 10→0同版本撤回不等于真版本回滚 |
| RAG08 | 单TXT、锁定本地检索/神经重排/14B V4、显式typed质量、新child/report/人工灰度，原unknown只GET恢复同request | 非任意资料/开放语义、原raw whole NLI支持或远端RAG准入 |
| C04 | 原驱动6UI写/2故障，none→inherit→selected→none、两入口同revision/full4、两409/两403，四实际计数0及清理 | selected当前许可与文本支持分离；保存/执行准入完整异常组合仍partial |
| 候选12 | 2234文件；1402 Python/2skip/9warn、254 Node；双冷迁移/类型/构建/隔离/清理PASS | 测试数不代表功能完成率/完整产品准出 |

候选12归档SHA256：`0077380d15405daef8a2349e23e0ae8a4893efecb7b6b6741cf4672ac1cd7339`。它是当前已验软件起点，不因新状态文档变化重打包或篡改旧manifest。后续代码变更必须形成新的候选、来源对照和受影响验收；未改代码可复用原工程证据，但最终周交付必须明确产品证据与最终源码的关联。

C01–C03原FAIL与同对象续段永久分列。C04错误原浏览器正文未采集，只记录真实status/url/白名单headers；另4个同query只读GET正文明确different_request/not_original_body，不冒原响应。正向采集用精确原Playwright Response正文，不能按URL/status反查一个旧CDP requestId冒原body。真实产品场景不得HTTP fulfill假结果/人工DB写代办业务；受控HTTP工程单列。

**统计口径：**181子视图当前16有界实现/159部分/6待实现；Console39仍16有界/23部分。上轮口头约53%仅按条目等权与“部分=50%”估分，不是验收完成率、工作量或投产指标；不得把正式`overall_completion_percent=null`改成53或以此预计剩余工期。

## 4. 已知账本残留，先校准再决策

这是文档状态残留，不是要求重新开发已经通过的功能：

- `project-state.json`/周账本`section48`仍可能并存旧C01的`accepted_product_writes=2`、`faults_executed=0`、candidate10指针和C03尾段next。以最新`product_c04`、候选12、顶部统一报告和独审为准；把旧值移入带case/source/time的history，不直接丢弃。
- WK04“撤权/Schema出口待复核”、WK13“深层质量窄列待处理”等旧blocker应按最新切片标“已验切片/完整范围仍partial”，不是一律清空。
- 周17项现6accepted/7in_progress/4planned；7项中已有大量有界证据。WK15已有候选12冷复现，尚需最终周冻结候选绑定，不能说“未实现”。完整26项`implementation_started=false`及21planned/5deferred未回映周成果，不能据此说全未开工，也不能批量改accepted。
- 评审范围差异：S48-C02原完整保存/执行准入判据PARTIAL，仅事先批准的READONLY_OBSERVATION切片PASS。周WK04完整工具生命周期、WK12全组合、WK13完整原型仍未准出。

维护三层：原完整任务 → 本周切片 → 实际case与证据。任何状态升级须写完成出口/证据/保留差异，不用测试数量、报告数或子agent完成数代替。

## 5. 可跟踪执行任务

以下全部交接为planned，B收到prompt后执行并在唯一周账本增加handoff_tasks或独立关联账本；不覆盖既有任务ID/结果。先HB00/01/02，只有发现明确阻断才做HB03；不能只整理文档而跳过真实未满足出口。

| ID | 负责人/依赖 | 要做的工作 | 完成出口 |
|---|---|---|---|
| HB00 承接及候选核对 | B主agent；先行 | 读基线、保留diff、查资源/lane、核candidate12摘要与文档sidecar | 给出当前源码/环境/未提交改动/资源认领摘要；无重复进程/未授权调用 |
| HB01 账本校准 | B主agent；HB00 | 校准第4节残留，映射26项↔17项↔最新case | 每个当前状态可追到原报告；旧FAIL/原字段历史保留，无批量虚假升级 |
| HB02 必交范围差异审查 | B1产品+B2契约+B3独审；HB00 | 逐M1–M4核WK03/04/07/10/11/12/13，把缺口分阻断/必要完善/后续外依赖；对照原型 | 一张出口矩阵：模式/入口/成功、失败、撤权、CAS、超时、unknown、取消、质量拒绝、证据/源hash/剩余；明确哪些仅工程、哪些真实业务 |
| HB03 仅修主线阻断 | B1/B2唯一文件；HB02 | 优先当前支持模式保存/执行准入与权限异常、双入口RAG配置/授权交接、未知恢复等确证阻断，复用现有handler/state | 产品页面能操作且后端真执行/真拒绝；作者定向验、非作者审；不可用/unknown不假成功，质量门槛不降 |
| HB04 集中产品准出 | B主agent单lane+B3；HB02/必要HB03 | 按冻结出口核文本双入口/必要多轮/最小受管确认、本地单文档RAG、真版本回滚与必要阴性；能复用且源码无行为漂移的原证据明确复用，不重跑凑数 | M1–M4各出口有当前支持范围、权威对象/回执/full4/revision、真实操作与失败出口；未通过项明确列出，不能仅截图或单元测试代替 |
| HB05 WK14最终冻结 | B主agent；HB04 | 锁源码、依赖/模型声明、质量政策、判据、支持范围，整理候选差异 | 固定manifest/archive/实际源关联表/未关闭阻断清单；只允许必要阻断修复，修行为即更新候选/受影响验收 |
| HB06 WK15/16干净复现及独审 | B主agent+B3；HB05 | 验证最终候选、冷迁移、SDK/双端类型构建、关键入口；对复用证据做来源/适用性核验，重验必要变更 | 原命令/退出码/原结果可重复，来源无逃逸、临时资源清理；独立判定周必验范围全部通过或明确未达，不自动到期通过 |
| HB07 WK17交付 | B主agent；HB06 | 提供启动步骤、合成环境初始化、用户操作演示、证据索引、支持/不支持及剩余任务 | 用户能照步骤在产品页完成文本/对话/RAG/回滚链；演示不需要手改DB或脚本代办业务；周账本/PROJECT_STATUS/state/plan/matrix一致 |

推荐文件：`docs/status/weekly-builder-delivery-acceptance-20261113.md`、`docs/runbooks/weekly-builder-demo-20261113.md`、对应`docs/evidence/weekly-builder-delivery-20261113/`。日期只作既有交付目标标签，实际执行时间/完成状态必须真实。已有同名文件则先读并保留内容，不覆盖其他作者成果。

## 6. 三路调度与时间点

B是主agent；子agent命名B1产品/双入口、B2服务端契约/授权异常、B3独立判据/验收（B3不修被审生产代码）。B负责共享文件/最终候选与单推理lane。先分文件再开工，不让两路共写main/router/SDK/CSS/迁移。待审成果进入交叉审查，再由B组合验收；不为填槽派无关任务。

北京时间：周三11月11日18:00关键出口；周四11月12日12:00必验结论、15:00功能冻结；周五11月13日12:00前交付。B以实际承接时刻核对，过期检查点如实记未达/已有证据，不悄悄顺延、不新开计时窗口。

当前风险HIGH。只有未关闭阻断、模型不确定性、最终范围、候选关联与复现事实改变才更新风险，不能因测试数降级。若周四冻结点必验出口未过：给出具体未达链路、原证据、恢复建议与对周五的影响；不能删必验RAG或降低质量后称交付达成。

## 7. 执行纪律与最小汇报

- 新实际场景先冻结输入/oracle/模型/政策/对象与写预算再执行；旧模型失败不重投/改答案/改阈值凑通过。必要变更后的新场景必须有技术原因与独立判据，不只换case名称。
- unknown先读原request/action/Run，不能默认无效果或自动重发；terminal后用明确parent/action新child，不伪称同Run恢复。每个新写子Run需原规则要求的新异人审批。
- 本机曾有追加/复制产生异常字节的问题：用完整bytes写入→读回比SHA；读取现文件确认编码，保留损坏原件。实际HTTP请求原bytes先档再parse，凭据脱敏；采集器失败与产品失败分开。
- 不反复跑完整测试来刷绿。先定向后独审；最终代码冻结时按最终候选执行必要隔离/冷启动/构建；无新变化就复用已经有效的检查。
- 终止/清理仅自有已核身份进程；保存原退出/清理结果。严禁以取消逻辑状态声称远端物理停止或副作用必为0。
- 每次汇报：主线走到哪→消除了哪一阻断→原证据→仍剩什么→周五风险。结束更新四个全局入口及唯一周账本，记录下一执行点，方便再次接任。

启动prompt：`docs/design/coding-agent-b-start-prompt-20261111.txt`。交接元数据：`docs/status/coding-agent-b-handoff-20261111.json`。
