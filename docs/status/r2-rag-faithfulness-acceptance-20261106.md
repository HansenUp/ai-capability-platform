# 本地RAG事实忠实度、引用支撑与语义质量统一验收

结论：本批本地有界事实忠实度、引用支撑和相对reference语义质量主线统一验收通过。八角色三槽已完成，最终新库真实UI7/7、固定候选与构建通过；R2整体仍未完成。

主线核对未偏离：上批已走通真实生成到发布，但数字单位/引用集合无法识别否定、错实体关系、引用不支持与答非所问。本批补的是质量发布可信性缺口，没有扩展R3或生产知识平台。

A实际下载并锁定官方MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli，CPU FP32/512完整pair无截断；B逐子事实实际所引片段NLI、量/极性/显式主体守卫、Embedding相关性信号/有限问句target、相对冻结reference双向原子覆盖；C捕获冻结/实际子Run/报告policy绑定；D展示分项与unknown；E显式配置模型/政策及提示重新核验；F真实产品操作；G独立安全；H独立未见反例和图像审查。始终最多3并行子agent。

新增generation.evaluation显式固定model_digest与cited-claims-nli-v1；旧无配置模式保持。Run只记录固定评测配置，不冒称已评分。来源预览与实际回归分别计算评测，任何unknown/unsupported/contradiction都不能被平均通过率稀释。权威管理summary不含cases原文，Console校验其policy/model摘要、all-cases分母和四最低值，发布时重新向Runtime核验。

真实验证：模型16专项、B20挑战4支持/16拒绝、质量全链/配置契约11、安全11通过。H另7未见挑战曾发现3真实误放：任意中文设备名错关系、同主题来源冲突、无连词多意图；父保留初始证据，新增query主体字面绑定、同主体同关系量/极性冲突unknown、多target及歧义主体unknown。原7新进程原样复测全部符合，额外省略问题主体的反例也被拒。模型/阈值未降，原20挑战仍4支持/16拒绝。不能将小型人工合成集当一般准确率。

实际产品首次完整1/1已验证正向固定模型生成/引用→显式固化冻结→实际子Run→v5质量报告→持久100%放量；另真实生成未知target样例→固化冻结/回归→报告与发布blocked；无命中0token、撤权旧Run/报告拒绝通过。父补捕获确认入口重算新评测（初次409保留）、Console旧policy whitelist阻断、手动令牌变更清旧报告、逐原子双向最多16条展示。H实际查看正/负报告与发布图并另存h-observed前缀，初始误放和图像不冒充最终候选。

边界：NLI分数不是校准真值概率，Embedding余弦只是相关信号；有限主体/关系/问句守卫不能做一般实体推理。仅单主题duration/cost/feature有界问题，开放/多意图/联合多跳/单位换算不支持或unknown；合法“质保服务”改写也可能低分拒绝。reference来自已验来源Run输出，不是独立人工golden，双向覆盖仅证明相对该冻结reference的语义覆盖，不能证明问题全部需求或通用事实正确性。原始来源全文/hash保留，评测元数据只存claim/source/query/answer hash及分项，不复制业务正文。

模型保留.local/rag-models：原Embedding/神经重排/Qwen加新增NLI共1,255,600,181bytes；NLI4文件445,217,532bytes，模型锁docs/models/rag-semantic-model.json，manifest3339822b2b876aaff3e840da4a93bbf13eff770293d1616a7dd8f85de8a49e58。推理离线，无remote code/付费调用/静默回退。单pair固定形状和8位分数保证重算稳定，infer_many首尾完整性核验，热cache不豁免模型hash。

固定源码1383文件，相对上批27修改/32新增/0删除；保留19历史桌面诊断排除，当前摘要0漂移。模型不在源码归档，候选用显式三个模型根和strict模型要求复现。最终迁移/构建、测试计数与服务清理均通过，见下方集中结果；未提交推送，181编号与Console16有界/23部分保持，R2整体未完成。

过程补充：首次最终组合发现旧生成/预训练/合成3个UI脚本未展开新的来源详情，已修为显式点击产品控件。旧候选验证被主动中断并保留证据，最终已从包含修正脚本的新归档完整重跑；未沿用中断结果宣称通过。


## 最终统一验收

|检查|结果|证据（docs/evidence/r2-rag-faithfulness-20261106）|
|---|---|---|
|全新数据库真实UI组合|7/7；strict正向/未知发布阻断，兼验旧生成/预训练摘录/合成/关键词/纯文本回滚与审批|mainline-ui-final.log|
|页面权限与异常契约|19文件58/58，与真实UI分开计证|browser-regression.log|
|Console完整后端|659通过/1已知warning|console-full.log|
|本批Runtime分组|54通过；模型16、scorer16、质量/配置11、安全11，最终源码全部纳入候选复验；未重跑全Runtime|models-a-actual-final.log、b-integrated-final.log、quality-actual-final.log、g-security-final.log及candidate最终日志|
|API契约/消息|122通过/1已知warning|api-contract.log|
|前端单元|738/738|web-unit.log|
|SDK/候选校验器|90/90|sdk-verifier.log|
|静态检查|19生产模块mypy、Ruff通过|mypy-final.log、ruff-integrated.log|
|独立模型/评测证据|B20项4支持/16拒绝；H原7项修后全部符合，另省略query主体反例拒绝；实际20+7结果均经产品parser解析|b-benchmark-final-integrated.json、h-independent-challenges-final.json、h-query-subject-omission.json、actual-independent-parser-final.log|
|固定候选|1383文件61核心文件，802通过/2非模型环境条件跳过/6已知warning；237第一方模块来自候选，工作区来源逃逸0|candidate-reproduction-final.json及candidate-reproduction-final.logs|
|迁移与构建|Runtime0022/Console0010_agent_revision及init_db冷启动、SDK/双端类型与构建通过，无skip-build|candidate-reproduction-final.json|
|清理与模型保留|4套自有夹具12端口关闭，私有合成令牌/DB/launcher缓存清理；故障副本与候选复现临时目录清理；4模型保留|service-cleanup.json、model-installation-final.json|

最终固定候选相对上批27修改/32新增/0删除，19历史桌面诊断排除保持；源码最终0漂移。全部模型strict要求启用，缺权重/坏文件不以skip计通过；2个跳过来自既有非模型环境条件。源码归档保留/private/tmp/r2-rag-faithfulness-20261106-candidate.tar.gz，权重显式外部根由冻结锁逐项校验，不打包入源码。

首次候选因3个旧UI脚本未展开折叠详情而主动中断，原manifest/archive/日志与中断说明保留；修正只涉及浏览器显式点击操作，随后完整重跑最终候选802项和新库7UI，不复用中断通过率。candidate-reproduction.json是最终成功报告副本，最终原件为candidate-reproduction-final.json。过去各批证据目录没有写入。

H查看的是首个修后完整UI，并将所见图另存h-observed前缀，报告包含当时准确IDs。最终组合覆盖本批常规faithfulness前缀图及JSON，父另实际查看最终正向报告、未知报告和持久100%图：同Agent faithfulness-ui-1793953705453@1，政策1cf0c87b9bd2613c4474d3cb59a3ed88bd9c5d891c6254bc9fdb4c5825ba6021，模型3339822b...49e58。正向1/1/1，未知虽事实/引用分项100%且reference约99.4%，仍因问题target未知而0通过并阻断发布；不把分数解释为一般正确率。

本批消除了旧数字规则的已验证误放以及新质量→固化→Console发布的接线阻断；本地代表主线没有剩余未解决阻断。人工golden、跨生成模型/提示版本的既有冻结集迁移、开放/多意图与全面语义质量继续保留，不能将本批有界闭环宣称为一般事实保证或R2全部完成。未提交、未推送、未接真实业务或生产。

机器汇总acceptance.json；分工r2-rag-faithfulness-eight-agent-plan-20261106.md；A–H报告与独立挑战/真实UI/候选日志分别计证。
