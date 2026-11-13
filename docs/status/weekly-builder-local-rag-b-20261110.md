# 本地单文档RAG主线复核（B）

当前仅准备，未启动服务、浏览器或模型。父负责owner/shared/global，B唯一新driver：apps/console-web/tests/browser/weekly-builder-local-rag-mainline-live.test.mjs；C独立冻结材料与RAG证据helper。原失败/原文/政策不改，不扩远端RAG或新模型。

## 最短支持产品路径

知识页以当前终端身份上传C新TXT，真实解析切分、显式构建预训练索引；不先做额外知识页生成。新表单step3只读RAG授权目录选该doc，明确generative自动选择pretrained/hybrid/neural-rerank，再明确faithfulness并读取当前generator/evaluator目录。应用固定doc/version/sha/index/四模型锁挂载，带当前目录token真实保存。随后同session local_real实际引用生成，原Run来源与生成UI读取；显式固化/新单用例集冻结/本人卡0%候选/当前兼容/新实际回归/report/人工10→0，原会话URL显式goto。

V1.2原型及acceptance-matrix gateway.knowledge.01—03保留“本地合成有界/部分”口径，非完整知识平台。当前初读未发现必须先改生产接线的阻断；旧faithfulness driver的手填human主体、额外预览生成、100%放量和旧来源不直接复用。

## 冻结来源与实际边界

case WB26-LOCAL-RAG01；C材料four-exits-c/local-rag01-frozen.json，新UTF8 TXT qingyu-retention-20261110.txt，input/oracle摘要与文件bytes/摘要、四locks及未消费marker已静态核对一致。driver读取原冻结对象，不添加同义事实、重排问题或修改oracle。

原producer为rag.retrieved：doc/version/sha、query hash、检索阶段/pipeline、citations、generation模型/实际usage/引用、evaluation固定配置；原target事件不伪称已有actual NLI评分，实际quality_evaluation来自capture.preview.rag_evidence及新回归/report。独立helper由C编写，B不镜像事实判据。

## 缓存政策不可混淆

默认generation.complete调用generative_model.generate_async→generate→lru_cache128 _generate_cached(root,manifest,prompt)。每次仍校工件，但相同key可能复用答案/token计数；quality.expected再次调用不是新native。新Run/新回归子Run与真正新模型dispatch必须区分，当前generation payload无cachehit/fresh/dispatchreceipt，所以driver明确actual_generation_dispatches=unknown_without_runtime_dispatch_receipt、generation_fresh_verified=false。父已决定本周沿既有V1政策，不清cache、不切V2、不加新策略；只验真实新child/当前来源/锁模型生成与事实质量产品链，非fresh算法复验。

既有V2是不同显式JSON/grammar合同、无输出cache；当前表单generative入口仅默认V1，不由driver偷改JSON切模式或拿V2资格替本次。

## Driver约束与静态预检

所有业务写均实际UI触发并经单次method/path permit，包括上传与neural-index；首wx全局marker、逐dispatch wx防重投。上传请求只断言原TXT/filename/synthetic，不改写。所有关键take及显式Runtime/Console GET先wx保存raw HTTP文本，再JSON.parse，另归档摘要；识别到credential回显只保存脱敏文本并FAIL，不能先把token落盘。无page.on无关GET归档失败门槛；原target/child events先存再验事实/引用/锁；同对象四字段/新报告/当前0%主体重验，不把灰度10→0算版本回滚。

当前node --check通过，尚待C helper精确producer校验与独审、父最终安全manifest及单lane。此处不记实际RAG PASS或模型调用数。


## 最终准备与交叉审查

C独立helper已稳定，B交叉发现并在派发前报告原helper把model.request与rag.retrieved顺序写反：真实runner先retrieved后request；C已修producer顺序并同步fixture，11纯离线反例通过，无实际case污染。B调用传原savedSnapshot，进一步核created full4config。capture.preview必须真实locked semantic模型quality_evaluation passed才允许下一步固化，report必须新child已评1/过1/同semantic锁；不把target仅evaluation配置冒成已评分。

A独立只读核RAG step3：目录token保留、模式invalidate顺序、generator→evaluator→bind重验与busy等待正确；未发现需要先改生产接线的阻断。最终node --check0、default disabled1SKIP（非产品PASS），B交叉重跑C helper11PASS，UTF8/NUL/SHA见b/local-rag-driver-prepared.json。当前全部只准备，无模型、服务或Chrome启动；父/C新readiness及唯一lane到位后才实际消费冻结RAG01。


## 原RAG01实际失败与下一显式V2路径

父唯一owner local-rag01-owner-01原Run已failed/RAG_GENERATION_CITATION_INVALID。新TXT解析/真实neural-index/当前四锁挂载/保存及登记执行snapshot、created原query/config绑定一致，20项来源/失败/清理检查见b/local-rag01-independent-failure-review.json。raw HTTP关键响应均已保存并核SHA。原events在helper前已落盘，只有created/context/error/failed，无retrieved/request/response；helper“model.request=0”是后续症状，原目标已权威失败。既有V1在生成返回后citation_refs拒绝，缺引用与越界无法区分，原生成text/rawstdout未持久化，不猜事实答案或native次数。无quality准出、无hold（答案/ack未通过），owner与Chrome清理报告齐，不重投原RAG01/不补[1]。

原输出丢失位置已报父：generative_model._generate_cached仅回text/token/finish，generation.complete在generation/pipeline建立前调用citation_refs并抛错；runner在RAG_RETRIEVED/MODEL_REQUEST前捕错仅写error/failed。后续如加public-only实际诊断保留原stdout/JSON/答案与摘要，不是修答案。

父明确选择新独立RAG02，复用现有BuilderRagProfiles的显式V2 checkbox和现成策略bounded-cited-chat-json-v2，不改V1默认/cache，不换模型/算法。B新独占weekly-builder-local-rag-v2-mainline-live.test.mjs：新TXT/index→manual Builder session→当前目录V2模板→完整提案/人工token保存→同对象actualtarget/质量，非NL自主；C先冻结新事实/引用/NLI门槛与四锁。总native可能含验证路径，不从新Run数推断总次数。

另父批准AgentBuilder.vue仅go()必要只读交接修复：已授权已保存draft、positive整revision、未dirty/unknown、savedKey/entryscope/editRevisionKey精确匹配且loaded rows同id/version/status/revision时，允许步骤nav查看metadata-free草稿。save原完整校验与payload不变；dirty后恢复原验证，身份变化先清旧数据。vue-tsc通过，新增weekly-builder-form-readonly-http.test.mjs仅HTTP工程验证待父实际Chrome；B未启动。V2driver将用实际四步表单nav只读核原full4/revision，不补metadata、不二次保存。


### RAG02 最终工程冻结

新独立场景 WB26-LOCAL-RAG02：使用既有显式 V2 模板、人工提案与确认保存，再由四步表单只读核对同 revision/full4，后接原 Run、固化、新 child、报告与人工 10→0。node 语法检查通过、默认关闭 1 skip、独立 helper 29 PASS；未启动模型/服务/浏览器。最终源码摘要见 b/local-rag02-final-source.json。V2 freshness 仅为现有元数据核验，未独立读取 native JSON 原字节；不推断总 native 次数。AgentBuilder 只读导航修复已有父实际 HTTP/Chrome 工程 PASS，保存全量校验保持。原 RAG01 失败不改不重投。


### RAG02 实际局部失败保留

local-rag02-owner-01 实际上传、索引、创建会话成功；目录 HTTP200 包含新来源，随后 getByLabel('知识来源', exact:true) 超时。仅三笔写入，无模板请求、保存或目标 Run，不算 V2 模型失败，也不算产品通过。owner_cleanup=true，原对象已清理，原场景不重投。新纯HTTP工程 weekly-builder-rag-select-http.test.mjs 默认关闭，拟记录真实 label/combobox 可访问名、exact count 与 options，再验显式V2模板完整配置应用且没有保存业务写；待父执行原源复现后只按必要修复两个选择框的可访问标签。


### 选择框阻断复现与最小修复

父实际Chrome纯HTTP before工程复现两个exact locator count=0，label名称含全部option文字；regex绕过可完成V2模板应用、保留0/null/false扩展，无保存业务写。原SFC字节快照见b/BuilderRagProfiles-before-a11y.vue。仅为知识来源、知识问答模式两select补显式aria-label，types通过，等待父after实际Chrome工程。新独立RAG03驱动默认关闭、nodecheck通过，C先冻23天新事实；原02不重投。准备摘要见b/rag03-prepared-source.json。


父实际 after Chrome 工程 four-exits-root/rag-select-http-after-01 已 exit0、1 PASS，两 exact count 各1（before各0）；显式 V2 模板应用完整保留扩展，未保存或执行业务。owned Vite关闭、私有资源清理 true。B独读原日志/summary/accessibility核实，选择入口阻断关闭；仍不等于RAG产品闭环。RAG03 driver352efc311c26b4cd368c8d01e5855c17846ec314b546e3d46003b825573f8bff和组件2cd516995ef86b1609c473145a5ba746f9009e56ce65bf53bd52bd8169e8ed50冻结，等待C readiness/父单lane。


### 规划只读证据与owner collector独审

复核原Run仅来自Turn持久packet，禁止query覆盖；当前token身份、会话归属、目标assignment/role/合同在RPC前后两次新读取重验；签名Runtime inspect重载原RunInput/created/fingerprint/canonical版本并刷新身份，响应签名和input_digest绑定原canonical witness，无新Run/保存。发现最终after != original使用Python等值可漏1/True等canonical差异，已报父建议canonical比较。owner collector只对原live中的有界RunID做GET，planning使用Console受保护getter；raw独占归档，非200/超时/脱敏标bounded_partial，不以collector自身model_dispatches0冒全链零模型。未改生产。


### RAG03 执行前收尾复核与排期风险

无rawPending/page.on response全量队列，关键take逐笔await原文wx再parse，显式GET20秒截止；清理为context/browser嵌套finally，owner进程有界兜底，不预称实际清理通过。readiness源码/判据/helper摘要均匹配且marker不存在，无必要代码变化。独审证据b/rag03-preexecution-cleanup-review.json。周五风险HIGH：NL必要多轮完整链、RAG03实际事实/引用/NLI与新child/report、WK12异常出口、双入口/双宽、周四固定候选及冷复现/准出仍待。真RB01已有独立实际PASS，与此前灰度10→0区分；不因该出口通过宣称全周完成。


### RAG03 原目标真实失败与后续因果复核

实际原Run run_ea44a4db04b548f79201 失败RAG_GENERATION_CITATION_INVALID；实际template/save/full4原配置明确V2，native0 typed解析GenerationConfigV2→generation_v2，并非由相同错误文案推断V1。V2只约束JSON answer字符串，引用成员仍由输出后citation_refs核；原native输出未归档，无法区分无引用或越界，不补造、不重投。尚无质量child/report。父批准保持03同输入/事实/锁，独立04显式使用既有V3成员GBNF，不增模型/算法；B只新driver，C新独立helper，原03不改。独审见b/rag03-independent-failure-review.json。


### RAG04 显式既有V3工程冻结

父批准的04保持03完整TXT/persona/query/fact/四锁逐字相同，只显式选择已有V3成员GBNF政策；原03引用失败与缺原输出限制不改。新driver eac8a200ae3fcf7119efc49d7cc850665873824b37202ff6ed7a890a5f2ac611、C新helper613e227224061637d76b3974ea27178de50ed7142bde4e4c53e6895bde4142d6，旧helper不动。nodecheck/defaultoff/24独立helper测试通过，C真实producer fake-native格式交叉通过。仅工程准备，未执行模型；fresh仍现有元数据、nativeJSON原字节未独验。b/rag04-final-source.json。candidate06增补新driver/helper/test后新增21/变更6，父最终冻结再核。


### RAG04 真实失败，不新增场景

原Run run_e8c3272bd16b414bab6f 失败RAG_GENERATION_FAILED，无child/report。实际V3 private诊断已由父root-recovery保全：Run/snapshot/model锁绑定正确，原native完整未截断/未脱敏，raw与captured摘要一致；schema摘要匹配冻结的source_count1 V3 GBNF。输出是重复文本、无引用、未闭合JSON，output_schema拒绝；220输入/255输出token接近256上限，但无stderr原文不能声称确切停止原因。V3成员语法约束合法前缀，不保证预算内完成。原失败不修答案、不加引用、不截短凑通过、不新case。初owner诊断collector因tokens元数据dict导致redact异常，父恢复清理另核，不能将最初失败收尾冒成功。独审b/rag04-independent-failure-review.json。当前RAG事实/引用/NLI/质量产品出口仍未通过，周五HIGH风险保持。


### 最终只读技术建议：当前FAIL与下一批分离

本批RAG04原native合同FAIL，不再新增case。V3无界text合法前缀不能保证预算内完成，仅提高输出token不消除重复风险。最快下一批优先复用已有V4，而不是新写算法：现有V4 checkbox、授权模板、typed路由、有限GBNF、质量/NLI绑定均在；旧round2记录14B V4 TG4-T02真实目标/质量/灰度有界通过。当前本机public lock合法、Darwinarm64、42工件及三权重分片全部存在/精确尺寸/无symlink，未重做全SHA或启动模型，不能将stat标available。V4既有独立generator摘要7431da2cfb5c92e288a2193b52e90cdd9443eb363b7aee8cf719bd6a2c9bd676，4096context/512output/180s，最多3段×30chars/总100；明确选V4后需另冻结其generator锁/事实引用/NLI与新child/report判据，不能修改04原0.5B四锁。历史授权内父可安排下一批，不需重复索取用户许可。若坚持0.5B则需新的显式有限policy/预算/grammar工程，成本高于复用V4；无修改重投不成立。前段盘点未充分利用旧V4已有真实出口，属于本路盘点不足，现纠正并保留原失败。资产只读证据b/v4-readonly-existing-assets-review.json。


### 父明确继续RAG05既有V4收口

父现明确以既有V4完成当前已授权本地RAG子批，不下载/开发新模型算法。B新driver、C新helper，保持03/04完整input/fact以及embedding/reranker/NLI锁，仅显式选择既有14B generator锁。已真实调用verify_model完成42工件全SHA验证PASS（5.795秒），不执行native/tokenizer/服务，证据b/v4-full-sha-assets-review.json。05driver最终5faa59669c240dbc85c3b2dd5089f1183410ba17948959c5279769ce8d2148cb；V4helper4a1192a597843ef6672faba77036dde254ee7504c957665f9c5d79dcef0f8ff6；syntax/defaultoff/30helper测试与C fake-native真实producer交叉通过。capture/regression/report等待300秒适配既有180秒native合同，仍有界；未降低事实/引用/NLI/新child/report门槛。b/rag05-final-source.json。旧04FAIL及collector恢复另保留。


### RAG05 最终原目标正确、正式质量拒绝

原Run run_ea4613e9641a4223ad45 完成，回答“澄湾站点的复核等待期是23天[1]。”，精确来源为新TXT同chunk；250输入/20输出/EOG V4，人工事实与引用有界通过，nativeJSON原字节未独验。固化预览HTTP200却quality_evaluation.status failed/passed false，未保存capture/dataset、新child或report，驱动按门槛停止。_question_target不识别“等待期是多少天”返回unsupported；逐句NLI所选证据是标题，quantity guard不支持23天；真正事实句字面guard通过但实际NLI全分布未归档，不能代称supported。不得降低阈值、修passed、换oracle或新scene凑通过。owner终态DRIVER_FAILED，services_cleanup/owner_cleanup true，browser_cleanup verified。本地RAG正式质量出口仍FAIL，周五HIGH。独审b/rag05-independent-quality-failure-review.json。


### RAG06 实际typed质量已固化冻结，发布授权步骤遗漏导致partial

local-rag06-owner-01 原Agent local-rag06-1794308019697@1/rev1、会话4ce2f377f7274e7abb4e5abf5fc6347c、原Run run_c60fc9da39d44a2588c8 completed，回答“澄湾站点的复核等待期是23天[1]。”，原来源/四锁/V4/generation绑定通过。真实typed质量preview passed，canonical→完整claim NN E0.9933544/C0.00275576；原atom E0.1717763/C0.7940933仍contra、只audit，全部origin/source/query/answer/pairs由helper独立核。

实际capture保存200（source_run_id精确原Run）、新dataset ceb94966-9b25-4581-af3d-3c63ad769145 创建/冻结200。本人卡核验200后0%publish401，原raw detail user token required。AgentLifecycle资源发布必须独立填写“资源发布用户令牌”，请求才带X-AI-User-Token；本人卡令牌只读且立即清空，不授权发布。旧faithfulness UI driver已体现该步骤，B从plain表单链迁移新driver漏填，是本路可避免遗漏，安全拒绝正确，不是typed NLI失败。

原regression/report未创建、未灰度；owner summary DRIVER_FAILED/services_cleanup与owner_cleanup true/browser_cleanup verified，无hold原DB已删，无法同对象续接，不能复原伪造或重投06。后续必须先纯HTTP工程验证资源发布令牌正确传入且缺令牌仍401，再由C冻新未消费场景；保原失败与门槛，不直接发业务API或新模型。独审b/rag06-independent-partial-review.json。


### RAG07 原对象只读恢复及后段边界

原 target `run_0f773ea156ae41798950` 正确回答23天并含引用，typed正式预览/固化冻结及0%候选真实通过。原唯一回归POST响应未归档，不能由网络等待推断NLI失败。独立GET-only实际UI从原reserved request `bf464f94-9c4b-43dd-8dc8-ccb2c2ba2edb` 找回原regression `a04815f3-3854-42b0-bd6e-db99abd68937` COMPLETED、新child `run_fca459187bab45109a22` passed。stage2独立归档child/events与正式report，typed9pairs（包括reference双向）核验通过；embedded发布引用依赖旧bookmark，未采用当前verified reserved request，等待失败且0写。新stage3手工既有发布页交接也未有灰度写入，原record明确0写/timeout且Chrome清理通过；父已清理原fixture，不恢复DB或重投07。不得把报告已通过提升为灰度整链/原driver自动通过。

RAG08仅作为未知恢复与引用交接bugfix后的新未消费场景，输入、事实、四锁与typed政策/阈值保持。新driver新增原POST精确UTF8请求bytes wx归档及派发前UUID/四字段/配置/dataset校验，所有header/body有限期限；未知只读核原request/rid，不重发POST。先真实SFC HTTP未知/错绑定工程与独审冻结，再父单lane实际。


### RAG08 本地单文档正式质量闭环有界通过

父唯一lane原 `local-rag08-owner-01` 实际exit0。新TXT→真实预训练索引/授权四锁V4+typed模板→人工保存/同revision表单→原target `run_2d72b090de654e4dbc2a` 正确23天[1]→显式固化/新冻结集→唯一原regression POST精确UTF8字节wx归档→原响应unknown后产品GET核原request `da790344-9e43-44e2-aa4f-ec04ea5ec368`/原rid `68d78137-ab34-4e59-9123-9cd2be2e7fa0`→新child `run_6519ff4fc92546599827`→正式report1/1→本人+资源令牌人工10%→0%两PUT200，最终published/0%。没有第二POST回归或模型重试。

B独立离线重跑实际child/report typedhelper，32原HTTP字节摘要、原POSTbytesSHA与reserved请求逐字段、完整四字段/四锁/文档/currentconfig、9pair reference/coverage/规范化源字段ledger与原低分audit均通过。服务/三端口/Chrome及private清理由父summary明确完成，见 `b/rag08-independent-final-review.json`。原07各partial/失败完整保留，不补为原driver通过。

该出口仅新显式typed-record规范化组合政策下当前公开单文档本地链；派生premise不是原检索quote，原whole/atom NN低分仍只审计。V4 target/child freshness按现有元数据核验，native JSON原字节未独立归档、全产品精确native总数未知；10→0不是真正版本回滚，不表示任意RAG/远端RAG/NL或完整R2全部完成。
