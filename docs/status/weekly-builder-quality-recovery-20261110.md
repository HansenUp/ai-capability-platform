# 第47节 RAG正式质量与更正恢复统一验收

2026-11-10：**本批有界主线通过，整周与完整R2仍部分完成。** 新RAG08已经在产品页面完成真实保存、目标Run、显式固化冻结、实际新回归、匹配正式报告、人工10%→0%。原回复未知后通过产品只读恢复同一次request，未重新提交回归。原RAG06/07及D01–D03失败保留。周五11月13日12:00目标和周三18:00、周四12:00/15:00检查点不变，交付风险HIGH。

A/B/C三个子agent并行，父负责共享接线、独占模型lane、候选和统一验收。仅本地合成及原授权指定远端规划；本次RAG沿用锁定本地模型，不接生产、付费或真实业务，不提交推送，automation保持PAUSED。

## 主线结果与适用范围

| 出口 | 结果 | 证据边界 |
|---|---|---|
| RAG正式质量产品链 | 有界通过 | 新单TXT、既有预训练检索/神经重排/14B V4生成、显式typed政策。真实目标/新child/报告/人工灰度，同对象同配置。不能泛化为任意文档、通用NL RAG或完整知识平台。 |
| 原回归回复未知 | 实际产品恢复通过 | 原POST UTF8 Buffer先wx归档；仅一次POST；响应读取有界，未知后GET原request/state，精准绑定原UUID/数据集/full4/Agent版本与实际新child。未知未被当作失败或授权重发。 |
| 发布引用交接 | 修复并验收 | 新consumer复用严格原request恢复：COMPLETED当前回执无旧书签仍能填提示；未知不沿旧书签；不同rid或配置/数据集冲突拒绝。提示后仍实际重算、本人白名单、独立资源令牌与人工确认。 |
| 旧提案更正 | Chrome工程与真实API分别通过 | 精确取消原action并读回→新候选→新人工确认保存→同revision四字段表单，旧确认写0。受控HTTP组件工程不冒同一次真实远端规划整链；真实SQLite另证取消旧action不可保存。 |
| 长输入与Unicode | 三入口工程通过 | 2000 codepoints含emoji/空白原文保真、不截断/规范化；2001原文保留且不派发。旧legacy入口不静默trim。 |
| 关键异常与390 | 有界通过、整体部分 | 4项真实SQLite/API撤权、CAS、丢回复unknown/逻辑取消；390实际组件历史/未知锁/401清理/质量failed与unknown出口。未覆盖全主线所有异常组合或全部390控件操作。 |
| 固定候选09 | 工程独立通过 | 2206文件，1337Python通过/2跳过/9警告，210Node通过；372候选模块零工作区逃逸；双冷迁移、SDK与Console/Portal类型构建通过，候选源未改，临时资源清理。数量不代表业务或完整R2完成度。 |

## RAG08原对象证据

| 对象 | 原始引用 |
|---|---|
| Agent/版本 | `local-rag08-1794310878268@1` |
| Session | `2df257f47903466fb8972a88a74776cf` |
| 目标Run | `run_2d72b090de654e4dbc2a`，正确回答“澄湾站点的复核等待期是23天[1]。” |
| 数据集 | `393f1fcf-3cf7-48cd-877a-8a169e302f14`，实际固化后新建并冻结 |
| 原回归request | `da790344-9e43-44e2-aa4f-ec04ea5ec368`，唯一POST，原bytes SHA `d53970854760375ac782ee8b6671c845408b99315b5b8584004baeec6edd448d` |
| 原回归/新child | `68d78137-ab34-4e59-9123-9cd2be2e7fa0` / `run_6519ff4fc92546599827`，COMPLETED，未复用目标Run |
| 正式报告 | `quality:68d78137-ab34-4e59-9123-9cd2be2e7fa0`，已选/验证/通过均1，publish_eligible=true |
| 发布 | 本人0%候选→匹配报告实际重算passed→人工10%→0%，两PUT均200，末态published/revision4/同报告 |

原回复触发`Bounded response deadline exceeded`，客户端保留unknown并通过现有页面恢复原request和原回归，未另发POST。这个错误不证明NLI失败、远端停止或具体网络根因。正式报告与实际新child证据已分别保存并用独立helper核对完整9pairs、原字段来源、完整claim、reference源支撑与双向NLI。独立helper复核不计重新数值推理。

原生成器native JSON文件未独立归档，不能据Run数量推断实际生成总调用数；保留V4本Run新鲜生成声明和来源校验边界。回归request原bytes与实际HTTP回执先归档再解析。主驱动正常exit0，owner服务/浏览器/私有目录清理完成、三个自有端口关闭、cleanup_errors=[]；浏览器profile依正常ownedBrowser关闭合同，无独立profile路径审计。

0%撤回属于同版本灰度撤回。真正双版本回滚由第46节RB01独立证据支持，不能与本次撤回混称。

## 新政策与旧失败

D01 V2r1、D02 V2r2、D03 scoped-atomic主例均未达到固定NLI门槛，原分数和完整候选保留。D04显式`typed-record-canonical-nli-v1`仅支持完整语法覆盖的单主体/单字段记录：从原来源字段按唯一`S的R是V。`模板生成派生声明，每个输出codepoint可归属来源字段或固定语法；不使用答案或分数生成模板，不修改原资料。固定本地NLI评估完整原回答claim，原raw whole/atom低分与矛盾保留audit，不能称原句NLI通过。

D04实际40场景符合独立冻结判据：5阳性通过，35阴性/unknown未放行。原主例canonical→完整claim E=0.9933544/C=0.00275576；原raw atom E=0.1717763/C=0.7940933保留。既有阈值、unknown拒绝、reference源支撑/双向覆盖均未降低。软件fakeNN与受控HTTP工程不代替实际D04和RAG08。

RAG06到固化冻结后driver漏填资源发布令牌被401拒绝，无新回归/report/灰度。RAG07正确目标、固化冻结、0%候选、新child和正式报告通过；原driver回复等待异常，Stage1实际产品8GET找回原对象，Stage2嵌入引用读旧书签超时、Stage3续接遇原监督收尾清理，两段灰度写均0，未准出整链。未恢复删除的DB或重投07。父临时hold脚本严格未匹配原进程而拒绝，未发任何signal；辅助误拼前缀GET404不作业务结果。RAG08在明确产品/harness修复及独立工程之后使用新冻结对象，source/query/fact/模型锁和阈值保持。

## 证据入口与复现

以下证据以前缀`docs/evidence/weekly-builder-20261110/`定位：

- 原RAG08：`local-rag08-owner-01/case/`中的`live.json`、`original-regression-request.txt`、`raw-http/`、原目标/新child events与`browser-cleanup.json`；监督清理见`local-rag08-owner-01/summary.json`。
- 独立质量：`section47-c/rag-typed-record-d04-independent-final-audit.json`、`rag08-target-capture-independent-helper-check.json`、`rag08-child-report-independent-helper-check.json`、`local-rag08-independent-final-audit.json`。
- 新产品工程：`section47-root/recovered-release-http-01`、`rag08-unknown-http-04`；01–03旧工程失败保留，不改通过。
- 更正/长输入/视觉：`a/section47-a-engineering.json`、`pending-unicode-final-http`、`typed-quality-profile-engineering.json`；关键异常见`section47-c/critical-390-independent-audit.json`。
- 固定源码：`fixed-candidate-09/manifest.json`、`source.tar.gz`、`report.json`与`report.logs/`；`a/candidate09-final-engineering-review.json`及`candidate09-rag08-source-binding.json`。32个实际执行源码与候选/工作区/执行时逐字snapshot匹配，criteria证据单独保存。状态/矩阵/计划三项交付元数据可在冻结后追加，须单列，生产/测试/helper不允许漂移。

复现使用已有离线依赖：`.venv/bin/python scripts/verify_weekly_builder_candidate.py --archive docs/evidence/weekly-builder-20261110/fixed-candidate-09/source.tar.gz --manifest docs/evidence/weekly-builder-20261110/fixed-candidate-09/manifest.json --output-report /tmp/weekly-candidate09-replay.json`。这仅复现软件/迁移/构建，不重投已消费真实场景；旧原场景wx marker与原事实保留。

## 周五交付风险与下一步

风险维持HIGH，未更改范围或截止。本次消除了RAG正式质量/发布和原回复未知恢复的代表性主线阻断；本周17项仍未全部接受。WK03/07的必要多轮真实链与旧pending/长输入工程分别计证；WK04 inherit/selected及撤权/Schema漂移产品路径、WK12文本/RAG/最小受管循环全套异常组合、WK13双入口与390全操作证据仍需按账本集中补齐。接下来保持三路：A剩余双入口/双宽度，B工具兼容与当前授权异常，C独立组合出口；父按依赖集中验收并形成周四候选。优先这些主线缺口，不扩模型、远端RAG或完整R3–R9。


最终C独审：`docs/evidence/weekly-builder-20261110/section47-c/local-rag08-independent-final-audit.json`，结论ACCEPTED_BOUNDED；A最终视觉与B作者独审分别见`a/rag08-final-visual-review.json`、`b/rag08-independent-final-review.json`。周账本已记录该accepted slice，WK03/04/07/10/11/12/13整体partial保持。
