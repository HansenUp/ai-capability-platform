# RAG正式质量V2 B设计与工程记录

本批针对RAG05原目标事实/引用正确但V1正式质量失败的真实阻断，新增显式cited-claims-nli-v2与local-rag-faithfulness-evaluation-v2。原faithfulness.py、V1模型/阈值/政策摘要、原05分数和失败不改；不换事实、不降低NLI或相关度阈值。

唯一生产文件services/runtime/src/runtime/rag/faithfulness_v2.py；作者测试services/runtime/tests/test_rag_faithfulness_v2_b.py。父负责retrieval/dispatch/generation/API/SDK/quality/current-source与报告适用，C负责独立判据/测试。当前为未接线native0工程实现，不代表真实NLI准入。

## 固定导出

- policy(model_digest, policy_version='cited-claims-nli-v2')返回独立政策与摘要，保留entailment_min0.8、contradiction_max0.1、contradiction_min0.5、semantic_relevance_cosine_min0.35。
- evaluate(answer, citations, query, expected_answer=None, *, model_digest, policy_version='cited-claims-nli-v2')返回独立V2 schema；原status/passed/scores/claims/relevance/reference形状保留，新增证据。
- source_premises(source, citation_ref)为内部纯函数，输出精确原文连续codepoint span供推理与独立测试；不能直接复制入正式metadata。

## 有界来源与常见时长问法

常见等待期/有效期/保留期/保存期/保修期/质保期/时长/周期的多少、几天、多久、多长显式识别，多个目标仍unknown。只新增同chunk精确相邻两行的唯一明确主体标题与单数量label:duration事实。原换行/冒号/标点字节不重写，无合成主体句、跨chunk拼句、任意多句合并。标题主体必须与query和claim严格一致；异主体、多标题歧义、同主体同关系数量或极性冲突拒绝。有条件/多个数量的复杂事实不在新结构范围。普通原文句仍参加原NLI，字面quantity/entity/polarity guard不替代真实阈值。

## 正式结果固定扩展

source_premises数组含candidate_id/citation_ref/kind/derivation_policy/start/end/offset_unit/text_sha256/premise_digest/source_sha256/scope_subject_sha256/scope_relation_sha256。偏移为unicode-codepoints，授权原chunk可以重建原输入；premise_digest是canonical JSON字符串域，text_sha256是原UTF8域。正式结果不包含来源text、subject或relation明文。

pair_evidence按确定性顺序含pair_id/premise_sha256/hypothesis_sha256/probabilities/status。pair_budget为maximum/requested/model_output_complete。source edge保留选中best字段并附完整candidates、每candidate的pair_id/概率/guards/verdict/selected/selection_reason；reference双方向也保留全部候选与选择理由。批次缺失、异常、非有限/不规范概率整体unknown；最多8claims、每cite8premises、3cites、源512字符、48唯一NLI pairs，超界不截好句并禁止推理。

## 软件验证与风险

作者27项native0定向测试通过，模型/embedding均明确fake，仅证明接口/守卫/隐私/预算，不证明真实NLI结果；Ruff通过。覆盖原连续span与CRLF、hash-only正式报告、常见时长、主体/极性/单位/矛盾/跨chunk、低NLI/缺结果/非法概率、预算溢出和reference全候选。

独立风险：NLI即使真实也可能误判，不能当真值；结构标题白名单有限，范围外unknown不自动拼接；新policy必须显式保存并进入current-source与quality绑定，旧V1报告不重解释。原05正式FAIL保持，只有C独审/父共享集成/一次新显式真实评测后才能讨论准入。


C独立合同审查回报：policy25项加Console异常4项组合29 PASS，覆盖同05原连续span/单句、错误数字单位主体、无关引用、冲突/注入/多意图、低NLI与非法概率不可literal覆盖、缺batchunknown、超48全hashpairs不推理、每cite支撑、reference双向全候选及正式hash-only重建。均fake NLI/embedding native0，不代表真实原锁NLI已支持；尚需父共享集成和唯一真实评测准入。作者稳定源SHA0010eb9ff6e2d5c55548330baa5101961273a911f7b040707598fcec4b640da3、27PASS日志b/rag-quality-v2-author-tests.log，V1源未修改。


## D01真实失败与另版r2

父唯一实际D01共13sourcecase全部原result完整归档，P02单句正例通过、11阴性不通过，但原05同输入P01不通过。原full-header精确连续span无guards，实际NLI entailment0.78501041/contradiction0.1983818未过原阈值；duration relevance新识别已通过。不能下调阈值或把unknown改通过。原faithfulness_v2.py SHA0010eb9ff6e2d5c55548330baa5101961273a911f7b040707598fcec4b640da3、D01script55b5aae97f60120eb05f3640abd0198e83872ea217c2b81184b051bfc5c12a47原字节保持。

父另批明确新faithfulness_v2_r2.py/policy_revision2，由read_bytes/write_bytes从原版构建；保留全部旧candidate，只按源结构追加namedsubject原start→紧邻fact原end的连续原span，排有限纯标题标签前缀，无补写主体/改写/跳行，不按分数删候选。policybody/result均revision2，新digest独立；父共享按version/revision精确dispatch，默认省略仍r1。新module作者33native0PASS/ruffPASS、sourceSHA c4f1a5547e3380133a76d4393da2ecd5d74937e08830e5c763658a3e1c0a3631，证据b/rag-quality-v2-r2-author-summary.json。

D02 C另冻17sourcecases：原13完整dict与期望保留+4标签/非白名单prefix/错主体/空行反例，4fault仍仅软件。新独立脚本weekly_rag_quality_v2_r2_diagnostic_b.py SHAe24af5edb144f0b197d7641e7b9f507fd1796f77bcb5fbbf5ac1007fc1a34b70，8门槛测试native0PASS；只import_r2且三approvedSHA/新evidence/wx新marker，旧D01不动。实际NLI仍等待C独审/父单lane，B未启动。

RAG06未消费driver/helper草稿已准备，显式V4+评测V2修订2，严格新profileid/-r2与config/result/policydigest、完整候选/原span/引用/新child/reportreference绑定，23纯Node检查通过、defaultoff1skip。此为工程准备，D02未准入不得出产品ready或实际执行。


## D02真实FAIL与后续作用域原子政策设计审查（未实现）

D02原17例：P01原header false、P02普通完整单句true、P03标题正例false，14阴性均不通过。新subject→fact原span实际E0.428756/C0.55077986，无guard；旧fullheader E0.78501041/C0.1983818仍unknown。不能降低阈值、删低分、重解释旧结果；06实际准入暂停。

后续可审方向仅对显式受管微格式成立：新独立政策把语义支持分解为唯一标题主体绑定proof与原子事实NLI。原claim必须闭合符合“同subject+(的)+同relation+(是/为)+单quantity/unit+允许标点/引用”，每个原语义字符必须被主体绑定或原子NLI覆盖；无其他修饰、否定、条件、比较、别名、额外关系、未覆盖区段。原子premise是原fact行，hypothesis是原answer中subject前缀后到引用前的连续relation/quantity原span，不跨引用删除字符后伪称连续，不补写主语、改写句子或跨chunk合并。结构proof必须含source chunk/header/fact与answer subject/relation/quantity/引用的原offset/hash及覆盖归属，正式metadata保持hash-only。任何源冲突/多主体/多标题/条件/未覆盖内容unknown。

关键风险与评审问题：不能看whole/atom分数再择优。structured-atomic mode必须在模型调用前由结构覆盖规则决定，完整匹配者固定走atom，普通句仍wholeclaim；全部wholeclaim低分/contra留作诊断并明确不声称wholeclaim已entail。whole/atom模型分歧是否仅诊断或unknown否决须C/父预先确定，不能看到D03后调整；若一律否决wholeclaim强contra，此路对当前D02必然仍NO_GO。原子NLI阈值仍E>=0.8/C<=0.1，literal/relevance不能覆盖低NLI。

建议如逻辑获C审：新faithfulness_scoped_atomic_v3.py、独立version/schema与tests，旧V1/V2r1/r2不动；父增显式config/dispatcher/current-source/metadata/report/profile/UI/SDK，V4及当前锁不换；C先冻结完整覆盖/错主体/条件/关系/跨chunk/源矛盾/模型分歧反例，先native0后唯一真实诊断。当前仅设计，未新增生产文件或执行模型；不接受结构语义分解作为显式新政策则应如实NO_GO。


## 已批准独立scoped-atomic政策工程

父明确预先选定新cited-scoped-atomic-nli-v1/schema local-rag-scoped-atomic-evaluation-v1：结构决定mode而非分数，完整scope+语义覆盖后以主体literal proof及原fact→原predicate NLI为准；wholeclaim全低分/contra只审计MODEL_WHOLE_ATOM_DISAGREEMENT，不声称wholeclaim已被模型蕴含。structured先限1claim/1所引source，reference同样独立全覆盖；有标题但结构无效unknown不fallback，清晰普通句固定whole-v2-r2模式。原policy与原D01/D02均未改。

新生产faithfulness_scoped_atomic_v3.py自有_models/infer_many，一次预计划全部whole/atom/reference唯一pairs，不临时改旧module全局，预算48不变。proof全hash-only：source header/subject/fact原codepoint区间、完整answer与atom原区间、每个语义/语法区域连续覆盖。C首独审发现条件问法/请求小时可能误过的2个native0漏洞，已用闭合query grammar/full query offsets与单位绑定修复，不以embedding兜底；D03未消费原30字节先保存，再C冻追加2反例至32。

稳定新moduleSHA716b72bfed03b16954d27fe8359ab81a04ab6d7d7d1098cfb00d9b7164379281；新独立scripts/weekly_rag_scoped_atomic_diagnostic_b.py SHA35bf85fe9f3462ac94b3ce7caa48d78214781430e9b8965d913bd2e5f662d176，默认prepare不import推理，execute三SHA/新evidence/wx新marker，sources逐原chunk不拼接、expected_answer原值转发，逐原result先档再source/query/answer全部span覆盖重建；4softwarefault不进native，KeyboardInterrupt明确partial。作者module32+script8共40native0PASS/ruffPASS，证据b/rag-scoped-atomic-author-summary.json/author-tests.log/diagnostic-prepare.json。C独审及D03真实模型gate仍待，不能把工程结果或旧诊断改作产品准出。RAG06旧draft仍暂停，需新scope配置/专用metadata parser与C新ready，不能沿V2r2准入。


## 最后独立typed-record adapter与D04

D03父唯一实际32例FAIL（原main/P03/refpositive未过，原atom E0.1717763/C0.7940933）；旧所有source/score完整保留。父与C预先批准最后明确表示适配器typed-record-canonical-nli-v1/schema local-rag-typed-record-nli-evaluation-v1/scope local-typed-record-canonical-whole-nli-v1，不再选择任意子span或换copula。唯一固定模板S的R是V。，S/R/V只来自原source字段；‘的/是/。’固定policy语法六origin逐码点证明，派生premise明确非原source quote。source全文必须完整header/单事实/语法/精确中性合成provenance注记，其他条件/否定/多字段/矛盾/coverage不全unknown；query与answer原全文闭合proof不省略。原whole与atom低分全audit，不参与typed决策；NN对完整semanticclaim，原0.8/0.1阈值，reference独立源支持和完整claim双向NN。

新production faithfulness_typed_record_v1.py最终06c8d486a2b1bd44f097f637bdf8010d76915344ae0bd7c6c3d15b0b1b1c4f6a；新script weekly_rag_typed_record_diagnostic_b.py ae72c0e8e73e7f6a989479c92a3262807378c13f81c759104e44cccd1fcd6540，作者20+8 native0PASS/ruffPASS，C独审与实际模型按父lane进行。source_full_span显式0..len/sourceSHA，semantic_coverage独立complete-source-field-serialization-and-whole-claim-nli;all-other-regions-explicit-syntax。

父唯一实际D04 rag-typed-record-diagnostic-01退出0，40sourcecases allmatch/PASS_DIAGNOSTIC_ONLY，4软件fault与6canonical软件fault不计native。B独读主typedcanonical→完整claim NN E0.9933544/C0.00275576；原atom E0.1717763/C0.7940933仍contra、decisioneligiblefalse。错answer24的canonicalSHA与正确23完全一致且不通过，未从答案反灌源值。证据b/typed-d04-independent-main-review.json。此为directNLI/embedding诊断，无Run/保存/capture/report/发布，不是RAG产品闭环。

RAG06未消费driver已切typed UI/policy/profile/scope，同RAG05TXT/query/persona/fact及四锁不变，旧V2/scoped draft完整bytes分别存b/rag06-v2-draft-original与b/rag06-scoped-draft-original。新local-rag-typed-quality-receipt-b.mjs+35Node tests严格六origin/source/query/answer全文coverage、完整claim NN阈值、raw审计分数/标签一致性、新child/reference source grounding/完整claim双向NN/report scope；纯Python真实producer格式但模型fake/native0的fixture，不冒数值重算。最终driver75792c53a792d8272fb113f5f426996aaa5fe36fac38ce90e6c867696d4bc4f5/helper653441b9e8b78f786ae4e04fa6ef5bea8088903ac1f137a1b2cf39db7168e513，defaultoff1skip/语法通过。b/rag06-typed-final-source.json/helper-tests.log，等待C新readiness和父实际唯一产品lane，B未启动模型/服务/浏览器。
