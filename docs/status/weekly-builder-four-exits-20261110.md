# 第46节统一验收：文本与真回滚通过，RAG正式质量阻断

本批继续按用户批准的三子agent并行计划推进。A自然语言/必要多轮与产品，B既有本地RAG，C冻结判据和独审；父负责共享接线、单模型lane、固定候选和全局账本。仅本地合成及指定远端规划服务，不提交推送，不接真实业务、付费或生产。

| 出口 | 当前事实 | 证据 |
|---|---|---|
| 自然语言完整链、必要多轮 | MT02有界通过：必要提问→创建/人工保存r1→精确更正并保留其余配置/人工保存r2→最终真实target→固化冻结→新child/新报告1/1合格→人工10%→0%。不包含长输入或旧pending失效全部反例。 | `docs/evidence/weekly-builder-20261110/nl-mt02-owner-01`；`four-exits-c/nl-mt02-independent-final-audit.json` |
| 真版本回滚 | RB01有界通过：同Agent两版本各自真实target、新child、新报告、100%发布后实际回滚v1；运行目录2→1与审计一致。不是灰度10→0替代回滚。 | `docs/evidence/weekly-builder-20261110/version-rb01-owner-01`；`four-exits-c/version-rb01-independent-final-audit.json` |
| 本地RAG | 尚未准出。V3原输出未闭JSON，显式既有14B V4在同TXT/问题/事实下正确回答23天并引用新来源；真实质量预览仍拒绝，未固化、回归或发布，不人工改分。 | `local-rag04-owner-01`、`local-rag05-owner-01`；`four-exits-c/local-rag05-independent-final-audit.json` |
| 统一固定候选及完整周必验 | 候选07工程通过：1031通过/2跳过、342候选模块、双冷迁移及SDK/双端类型构建通过，临时资源删除。四出口整体仍未完成，关键异常和双宽操作未全验，不提升完整Builder/R2或本周17项全部完成。 | `fixed-candidate-07/report.json`；周任务账本 |

## 实际对象及结果

MT02目标`agent-b3e2544ac64e13455b4e76e08caaddb4@1`，target `run_41a3e79b09564ca490da`，报告`quality:7dba8502-4226-48cb-9122-3947a3deb056`。三次原规划各有已核原响应与受管证据，最终target和新child的实际CLI回执绑定最终完整配置。报告只证明本地合成文本参考一致性，不代表通用自然语言能力准入、事实/NLI或所有异常覆盖。

MT02业务断言和1440/390终态截图已完成，但原driver在旁路响应`response.text()`归档等待。父先以原身份只读保存最终会话/报告，再仅关闭已验专属Chrome，释放旁路等待。原进程自行落盘PASS/0%/ended，退出码0，旁路warning1，browser/owner清理均通过。独审结论包含此受控收尾干预，不称为无干预脚本执行。未来driver增加有界旁路drain及定向反例；原执行源码完整快照保留，不回填为旧执行已覆盖新修复。

RB01目标`version-rb-1794300035844`；v1 target `run_531b3e620bac4b67ad0b`，报告`quality:86be8eb4-e848-4dc7-83f4-8679930042c1`；v2 target `run_cc0df7a92e214f23af23`，报告`quality:381732c4-39c7-4c2d-8c42-76a7c4ca95dd`。各版本独立1/1，实际rollback/audit通过，没有补发回滚后的新Run。原8项源摘要中7项一致，1项语义历史组件被A并行修改且旧完整字节未快照；该组件不参与回滚链，独审记录此例外，不冒称8/8原字节可复现。

RAG03原target `run_ea44a4db04b548f79201`报`RAG_GENERATION_CITATION_INVALID`。已核保存的是V2，typed配置派发到V2，共用引用校验器导致相同错误码，不能认作误走V1。原生成原文未保留，缺引用与越界引用的具体原因未知，native总次数不补推断。三个原失败及NL-MT01 unknown、CLARIFY-D02诊断接口404均保留，不重跑凑通过。

RAG04保持同输入，显式既有V3，target `run_e8c3272bd16b414bab6f`原生220输入/255输出，开头23天后重复来源文字，JSON未闭合且无引用。原生失败原文、模型/Run/身份绑定及摘要已保全，严格合同拒绝，无答案修补。父新增可选诊断收尾曾因令牌元数据字典引发TypeError，原owner无summary；保留此失败。父只读恢复归档后SIGINT已验专属夹具，PID退出、runtime/console端口关闭、私有目录删除，Chrome原清理回执通过。原Vite端口在ready消失后无法独立复核，明确保留该限制。修复过滤非字符串元数据、可选诊断异常不跳过清理，并以元数据反例验证后进入候选07。

RAG05显式选择已存在且完整42文件SHA核通过的14B V4；原TXT、问题、人设、事实及Embedding/重排/NLI锁不变，生成锁单独冻结为`7431da2cfb5c92e288a2193b52e90cdd9443eb363b7aee8cf719bd6a2c9bd676`。目标`local-rag05-1794302369887@1`，Run `run_ea4613e9641a4223ad45`原答“澄湾站点的复核等待期是23天[1]。”，250输入/20输出，显式EOG、有限语法和新TXT引用匹配。原生JSON字节未独立保存，不能将摘要元数据冒实际CLI文件独验或推断整链native总次数。

RAG05实际capture-preview的`quality_evaluation.passed=false`，未创建正式capture/dataset、新child或report。当前冻结政策不识别“等待期是多少天”的问题目标；所选逐句NLI证据为文档标题，neutral 0.9890452、entailment 0.00143247，出现数量支撑不足。事实句与标题分行，当前政策不做标题与下一句联合推理；事实句全部NLI候选分布未归档，不能把人判事实正确改称NLI已通过或已证误判。旧判据、门槛和失败均保持。RAG05原owner正常失败收口，服务/Chrome/私有目录及三端口清理通过。

## 产品修复与验证边界

- 新增当前身份/目标/原turn绑定的只读规划证据入口，复用双向签名inspect；不生成Run或授权保存，保留unknown锁。原始canonical UTF8见证避免JSON数值投影差异。读取前后typed来源漂移加固为执行后独立增量，不冒原MT02已覆盖。
- 已保存且未改动的同revision草稿可只读查看四步配置；保存校验、编辑后必填项及权限/unknown锁保持。实际Chrome工程验证无业务写入。
- 两个RAG下拉框补准确可访问名称。实际Chrome修复前可复现定位失败，修复后可选择、读取并应用显式模板；原RAG02失败不改判。
- 四步表单继续为V1.2主入口。新增NL历史证据为辅助区；完整组织/权限树、全390操作、灰度滑杆等差异保留，不以终态截图算全量原型验收。
- A实际检查四张原图：MT02两宽终态无明显溢出，但旧对话警告与已发布状态同屏有理解成本；HTTP390截图存在重复区域栅格疑点，尚未证明DOM重复，不宣称390视觉全通过。见`a/final-visual-review.json`。
- RAG05首次`shutil.copyfile`源快照7份不完整，原目录保留；派发哈希全部匹配当前源，改以read/write/readback保存`rag05-verified-source-bytes`，11份逐字与派发摘要一致。候选归档使用完整read_bytes，不采用失真的快照。

## 周五上午交付风险

目标仍为北京时间2026-11-13 12:00前，风险 **HIGH**。周三18:00检查NL/RAG实际出口，周四12:00必验结论、15:00功能冻结均不顺延。当前主要风险为RAG真实质量发布链、长输入/旧pending/撤权冲突unknown等关键异常、双宽度操作和最终固定候选复现。已经通过的文本及真回滚出口不再重复消耗模型验证；本批未将范围降低或到期自动标完成。

下一批仍按三路并行：A先复现并修旧待确认语义提案的继续更正入口、长输入与同revision交接；B优先补RAG质量证据完整性和政策适用边界，明确问题目标与标题/事实来源合同，再做当前撤权、冲突和unknown出口；C先冻独立阴性/政策适用与390可用性判据，交叉审查。父负责显式合同/共享接线与单模型lane。不直接重投RAG05、换简单文本、降低NLI阈值或把unknown改通过。上述下一批尚未执行。

候选06原工程947通过/2跳过保留，但其owner含已发现的诊断清理缺陷，已由候选07替代。候选07源码变化、冷启动、构建与独审证据单列，不将工程数量视为业务准出。

C已逐一核候选07的2138个归档成员与manifest；最终写账后仅`PROJECT_STATUS.md`、实施计划、验收矩阵三份操作文档变化，代码/配置/测试源零漂移。见`four-exits-root/final-source-audit.json`与`four-exits-c/fixed07-independent-member-source-audit.json`，不将文档更新冒未变更的历史归档。

实时账本：`docs/status/weekly-builder-tasks-20261110.json`。本批结论为**部分主线通过，RAG正式质量仍阻断；四出口整体未完成**。
