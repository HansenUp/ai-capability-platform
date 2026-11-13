# Builder RAG模板、实际来源与NLI质量主线

本批产品增量已实现当前身份目录→明确模式模板→人工保存→真实隔离Run→原Run持久来源→人工固化→冻结数据集→0%白名单候选→当前兼容性→新回归与实际逐条事实报告。来源模板不保存、不授权、不执行；模型缺失不回落关键词，已有不兼容工具/独立生成/辅助模式或非公开数据不默删、不降级，未知扩展保留。

新增BuilderRagProfiles.vue/builder-rag-profiles.ts，复用ragReference等严格契约；两个模式为关键词摘录、预训练混合检索/神经重排/固定本地生成。搭建规划模型与RAG生成模型独立。所有短用户token发送后清空，不持久化。身份/租户/目标变更拒绝迟到投影。

Debug新增独立读取原Run来源，绑定当前actor/session及原attempt/debug/target/snapshot/runID，按原冻结快照RAG pin解释真实RunEvent；不伪造DebugEvent，不使用后来编辑的草稿替代历史pin。completefalse不展示为完整来源。source401/403/404清引用、派生输出、usage与质量入口，保留原attempt/fingerprint/revision和inspect/ACK出口；不会把来源撤权当作需要重新执行。预览和回归报告复用FaithfulnessEvidence显示逐条支持/中立/矛盾/未知，不把仅有评测绑定当实际NLI。

## 首次真实整链（原夹具已结束）

唯一成功batch run-1794070726331，h8-builder-rag-profiles-live.test.mjs在H8_RAG_QUALITY=1、仅neural_generation场景下1/1通过（约159秒，共享CPU负载）。业务步骤全部产品页面操作，无route mocks或测试API写入。完整stage见c-rag-neural_generation-run-1794070726331-live.json；原始实际NLI报告见c-rag-neural-run-1794070726331-actual-NLI-report.json。

- Agent h8-rag-1794070727368@1，session e523e8df099e4c9e8f92d3c7de88f209；仅一次prepare/execute/ACK。
- 文档63c0b732-1bd6-4e92-afb0-025535dd6adb；实际建预训练索引。生成status generated、input/output tokens及全部来源/模型摘要与原配置一致。刷新后恢复同attempt 31f1e05e-1ca8-4eb9-8c1a-7d69c1f20dae，独立来源读取不增加DebugEvent。
- 人类核对并固化输出，数据集2fd9a917-5c74-4645-ad18-f471a8cd47e8冻结；人工0%候选只允许human:alice。
- 当前compat通过，执行新的实际回归，报告quality:e2965920-48a7-4591-9e50-ac16e6d3cfe6，1选中/1已验证/1通过。实际评测模型MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli，固定policy cited-claims-nli-v1。单条事实支撑entailment .99346981 / neutral .00440138 / contradiction .0021288；语义相关 .69930783。这是固定合成用例的实际有界结论，不是通用正确率或已校准事实置信度。

## 同报告灰度出口

新增h8-builder-rag-canary-return-live.test.mjs通过产品嵌入发布面板续接同Agent/版本/报告，1/1通过（72.58秒）。先重新核实际报告和发布闸门，再明确10%灰度，权威revision2→3；再明确回收0%，revision3→4。human:alice白名单始终保留，唯一两PUT /canary携带expected_revision2、3。无新Run、capture或regression，无100%放量；这是同版本回收灰度，不是将旧版本回滚为100%的rollback API。证据c-rag-canary-1794071332502-receipt.json，最终流量0%。

## 定向检查与边界

RAG helper6（含实际Vue reactive代理），Run来源helper4、旧Debug4及质量/回归helper11均通过；相关集合存在重叠，不相加为整体质量结论。RAG HTTP4、来源HTTP3（包含先有旧答案/引用再source403，内容消失且ACK/inspect保留）通过；types、UTF8/NUL及diffcheck通过。1440/390实际截图保留，390页面宽度断言无全局横溢出。长原始事件details展开后整页较长，不能仅凭缩小的长截图声称所有文字视觉细节已完美。

关键词来源/模板/真实执行、同Run来源恢复和显式固化已在旧一次性夹具验证；当前完整NLI→候选→回归→灰度仅代表上述神经模式用例，不泛化所有RAG配置。神经preview/capture会重新生成并执行来源/NLI核验，不能称纯固化零推理。本批不替代7B NO_GO或14B独立准出；不接真实业务、付费模型、生产或提交推送。

## 历史失败与证据完整性

首次真实keyword运行生成了正确摘录，但DebugEvent未投影rag.retrieved，原强来源断言失败；其原Run实际持久存在。neural随后被未ACK的本人账本正确阻断，不能算模型失败。通过产品页面精确恢复原keyword终结回执并ACK，无重execute；新增Run来源只读接口后改读真实RunEvent，未伪造旧事件。

后续两轮采集失败包括readEvents异步暂空/折叠details，以及神经来源嵌套pre选择歧义；断言保持完整，只修等待与直系定位。失败当前COMMITTED回执均由页面显式ACK，独立cleanup文件保留。另一次neural预览/固化实际成功后，旧“只读0 POST”尾断言未随新授权分支更新，2!==0失败原样保留，不重投capture。

早期固定名c-rag-keyword-live.json和c-rag-keyword-recovery-ack.json曾被后续检查点覆盖，不能声称旧JSON完整未改；最初详细失败log、截图和各ACK运行log仍保留，当前新检查点另存c-rag-keyword-run-evidence-first.json，旧neural依赖锁JSON另存original-lock。此后全部使用唯一batch JSON/截图，成功run-1794070726331与canary-1794071332502证据没有覆盖。旧25分钟夹具结束清库后，未宣称跨夹具恢复旧Run；成功完整链是在新2小时有界夹具的新Run上完成。


## 新夹具fresh依赖串行复验与RAG版本续建

旧50075夹具实际仍在另一serve分支wait1800，提前结束清库；父已修两分支均使用显式有界lease。未通过恢复旧SQLite绕过业务，也未声称配置即证明已活过30分钟。新52876夹具中按同冻结需求新建了完全独立对象，以下为新成功证据，不能与旧对象混用。

fresh-neural-1794072338554主链1/1通过172.66秒：Agent h8-rag-1794072346366@1，session a76b453ea14143b5ae9b10c154e645c2，原source Run run_d5bfb6c0881841258963，attempt90813893-3c0d-4224-9dd8-4b3864363ddb，capture7df2b582-3134-49fe-ad4a-fce52118b7a9，冻结集9c89ab02-1c18-44c5-a4f1-c398f0ee1073，实际NLI报告quality:20844fb2-2a9d-4fb8-9e6e-9badf655f2d7通过。c-rag-fresh-neural-1794072338554-checkpoint.json逐权威阶段记录最小IDs，不存token；完整来源c-rag-neural_generation-fresh-neural-1794072338554-live.json。

同对象fresh-canary-1794072657035续接1/1通过71.72秒：0→人工10→人工0，revision2→3→4且human:alice白名单不变；唯一两canary PUT，无新Run/capture/regression。逐回执c-rag-fresh-canary-1794072657035-receipt.json。

第三步fresh-rag-fork-1794072938424真实产品复制v2并确认保存1/1通过12.44秒。确认前只待确认提案且不存在v2 Agent；完整persona/model/harness/config含检索、生成、NLI pins和扩展，JSON类型与值均和v1一致。确认后v2draft/revision1/eval_run_ref=null；v1完整对外行before==after（revision4/canary0/原白名单/报告均不变）。新v2session bb2f8f1c79fefc3a79f18256fd44573b2ae89ea39766adeb35f95071bec0d32b，capture/dataset/regression书签全no_bookmark。

另外明确只读将v1旧quality报告传给v2 evaluation，实际返回blocked、formal quality source binding mismatch。该评价路径不依据draft状态拒绝，且四字段配置摘要相同，因此这里验证了版本绑定，不能仅以v2尚未发布代替质量隔离证明。唯一两产品POST为fork与人类confirm；无调试、固化、回归或发布新写。全部receipt及oldReportEvaluation保留c-fresh-rag-fork-1794072938424-receipt.json。

三步是依赖串行的不同验收出口，不能把3项通过泛化为完整R2或任意模型质量。后续自然语言模型选择RAG模板尚待独立v5，以上均使用明确人工RAG模板入口，不计作自然语言RAG已通。
