# A路多轮来源与产品交接初核

日期2026-11-10。对应WK-03/07。状态为只读核对完成，生产实现未修改，待父冻结WK-02合同与精确文件认领。本次无模型、无网络、无服务启动。

## 当前可复用基础

- builder_human_sources_v1保留完整有界human/assistant历史，并仅将当前human与连续已完成clarify链纳入可选来源。助手问题仅作为上下文，不成为值来源；取消、失败、已提案的旧轮次不会复活为可选编辑。
- compact-v4已有原文selector、严格typed lowering与context引用，不需要模型重写JSON值。v3/v4按持久协议和合同摘要重验。
- builder_semantic_service_v1已有实际持久会话、预览、模板新增单独确认、human intent witness、保存前来源/授权/CAS及未知后只读恢复。
- BuilderSemanticIntent已有真实clarify显示、回复输入、原请求读取、模板确认与未知逻辑取消；后续实际保存沿用BuilderAssistant待确认差异区。

## 真正缺口

1. v4没有supersedes字段。底层v1每字段只允许一个claim；同字段跨轮更正没有明确“旧值/旧来源被哪条人类更正替代”证据。当前“只选新字段”不能证明此前已知字段被有意替换。
2. 已有草稿修改要求所有四项继续来自当前/连续clarify原文。基线只绑定摘要，不提供经过明确用户意图的保留语义。因此“只修改人设，其他不变”不能完整重用已保存配置，不应强行让用户重发全部JSON。
3. builder_semantic_preview_v1._contains(candidate.config, baseline.config)逐值要求旧配置完整相等；即使用户明确要求改已有字段，也被统一转为existing_configuration_requires_explicit_change_confirmation。当前意图确认没有解除该理由的独立变更合同，产生持续澄清。
4. UI只呈现latest提问及完整预览，没有完整多轮/字段更正摘要，也没有明确标出“保留基线字段”和“本轮替代字段”。旧提案尚未解决时依旧阻止新规划，这是现有安全边界，不能直接解除。
5. assistant_result历史已保存真实澄清，但服务对资源不兼容用固定英文后备问题；应把“模型原始澄清”和“服务端兼容阻断”分开显示，不能冒称模型问过该问题。

## 最小方案建议

新增显式v5合同而不修改v3/v4语义。新版本由父独占packages/contract、版本注册及共享Runtime接线，A仅消费父冻结合同。v5仍保留原wire，不二次修补；每字段选择绑定原human来源，并通过显式supersedes定位旧turn/字段/原引用。来源不完整、旧引用不存在、跨目标、字段不对应或更正语义未确定即澄清。

对已保存草稿的部分修改，需显式区分replaced与kept_baseline，不让“缺失”自动变继承。kept_baseline只引用当前权威baseline及其摘要，页面完整显示，最终人工确认绑定完整候选和revision。用户实际请求“其余保持”作为整体验证来源；基线保留不是模型新生成的值。对新建草稿仍必须补齐必要四项，不从模板猜用户意图。

config修改应是有明确路径/旧值来源/新原文值的受约束patch或显式完整replacement，两者互斥；未声明修改的字段/扩展/null/数组原样保留。不能直接放松现_contains保护；只有新版本完整变更证据有效，且模板/授权兼容均通过，才进入原有human intent确认。

本周优先最低可交付切片：连续必要澄清双轮 → 已有人设精确更正且其余字段显式保留 → 同对象人工保存与表单一致。长输入仍严格拒绝，不用截断或更大预算掩盖。

## A路建议精确文件认领

等待父批准，以下仅为建议，不是已写入授权：

- services/console-api/src/console_api/builder_semantic_preview_v1.py：增加显式新版本消费分支；旧v3/v4保持。
- services/console-api/src/console_api/builder_semantic_service_v1.py：新协议来源/确认重建接入；共享路由本身不改，若父负责本文件则A提交纯helper供父接线。
- 新services/console-api/src/console_api/builder_semantic_revision_v1.py：纯变更证据/基线保留辅助，不包含DB写入或执行能力。
- apps/console-web/src/builder-semantic-intent.ts：解析新版本、更正与来源展示形状。
- apps/console-web/src/components/BuilderSemanticIntent.vue：完整历史/原问题、明确回复/更正、kept/replaced摘要与原有确认交接。
- 新services/console-api/tests/test_builder_semantic_revision_v1.py与现有test_builder_semantic_service_v1.py中A专属新增测试；若现有测试父持有则独立新模块。
- 新apps/console-web/tests/browser/weekly-builder-multiturn-http.test.mjs：挂载HTTP工程交互验证；不会宣称真实模型或真实整链。

不认领Contract、Runtime、main/router、SDK、迁移、CSS、BuilderAssistant共享入口或全局清单。

## 定向验证

合同层由父验证supersedes真实性、same-field/turn绑定、kept_baseline版本指纹、替换/patch互斥和非法/重叠路径。A服务层验证连续clarify原问题/原人类回复、完整保留、显式更正、旧witness失效、CAS/撤权/未知不可重投。UI验证历史与原问题、已知字段保留/替换摘要、人工确认/继续保存、身份变化清理及390宽度。

现有v3/v4服务/来源/预览测试继续作为兼容回归；真实模型和独立场景由C冻结并经父单lane执行。测试计数不作为WK-03/07完成证据。

## 当前基线定向复验

只运行无模型/无网络的既有来源、v4与纯预览测试：

`PYTHONPATH=packages/contract/src:services/console-api/src .venv/bin/python -m pytest -q packages/contract/tests/test_builder_human_sources_v1.py packages/contract/tests/test_builder_semantic_extract_v4.py services/console-api/tests/test_builder_semantic_preview_v1.py`

结果55 passed（2026-11-10本工作区）。这是现有合同基线，不是新v5或WK-03/07完成证据。

## WK07首切片交付检查点

父确认四个文件认领与C冻结后，仅补v3/v4已验证历史、真实模型问题/服务兼容阻断分开展示、原人类澄清回复上下文及身份切换清理。没有改Contract、service、preview或共享入口，没有伪做v5/kept/replaced。

新增Node工程测试3通过；本地直接vue-tsc --noEmit实际exit0（stdout空）；先前pnpm无输出已中断exit130。浏览器首尝试缺playwright、第二次使用父提供现有入口但Chrome启动即Browser.getVersion closed/SIGABRT，原日志均保留；必要require_escalated重试被用户中止，工具返回aborted by user after 215.4s，没有成功执行或新日志证据。故浏览器、1440/390及真实模型/产品整链均未验通过。

证据与四文件SHA见docs/evidence/weekly-builder-20261110/a/slice-summary.json。按父指令暂停新增实现，不运行长测试；本切片只算WK-07部分工程交付，不标整项完成。

## V5消费切片

父提供最终v5共享合同后，A仅修改前端认领文件：严格校验v5明确版本、持久版本、原wire、binding与resource副本、四字段完整覆盖、exact evidence keys、set/replace/keep、Unicode原文span、明确基线保留、未知版本拒绝与不授予动作权限；UI展示每字段原文设置/明确更正/明确保留及原引用。旧v3/v4兼容保留，不改父Contract或后端。

新6项Node工程测试通过（包括20种证据突变拒绝），本地vue-tsc --noEmit实际exit0；未运行浏览器或模型，不重试用户中止的提升操作。摘要与当前四文件SHA见docs/evidence/weekly-builder-20261110/a/v5-consumer-summary.json。仅消费实现可集成，不标WK-03/07真实链完成。

## 原人工保存结果受管读取界面

按父最终GET/POST合同，新增明确的一次读取操作：先GET只读核对、仅not_started且request_issued=false并人工勾选才允许一次无body POST；派发前保守置unknown，普通历史读取不清该锁。只读恢复即使返回not_started也不把已派发请求改为可重投；完成回执严格绑定原tenant/user/session/turn、parent/action及新child，显示same_run_resume=false、不授权或执行后续动作。后台须配合父实现的派发前持久意图与原Run只读查询。

当前8项Node工程测试通过，本地vue-tsc --noEmit实际exit0；证据及四文件SHA见docs/evidence/weekly-builder-20261110/a/confirmation-consumer-summary.json。不运行Chrome或模型，未宣称真实端到端。

## V5在途逻辑取消合同消费

根据父新增后端出口，取消解析与展示按版本区分：v5 creates_run=true保留可能的受管准入，runtime_run_id须匹配原持久请求或明确null，admission始终unknown；仅逻辑收口、阻迟到提案，不冒未创建Run或已物理停止。旧v3/v4 creates_run=false兼容。当前11项Node通过，直接vue-tsc exit0；摘要与四文件SHA见docs/evidence/weekly-builder-20261110/a/v5-cancel-consumer-summary.json。

当前组件busy时仍禁止并发取消；同页面可在请求超时后只读恢复原planning/unknown并取消。未增加立即终止本地等待控件，已向父报告此交互限制，不宣称已完成真实在途取消UI验收。无浏览器或模型调用。

## 本地结束等待出口补齐

按父追加要求，busy时新增“结束等待并核对原请求”：只AbortController.abort当前等待，不增加sequence，不重发、不宣称Runtime/远端停止。原plan/intent/cancel catch继续以原requestId/turnId保持unknown；consumer派发前issued锁持续存在，普通history不清。用户重新提供令牌只读核对，再显式逻辑取消。consumer GET重核前清未派发旧not_started缓存，避免重核失败仍采用旧状态。

该改动解除上一节“必须等150s”的源码层限制；真实浏览器交互尚未验证。当前12Node通过，直接vue-tsc exit0；正常结果处理和身份清理保留。最新四文件SHA及源码审查见docs/evidence/weekly-builder-20261110/a/local-wait-final-summary.json，无Chrome/模型调用。

## V6唯一原文引用消费

父保留V5真实失败后新增显式V6。A前端按原wire的ref/quote/pointer、eligible原human唯一quote、服务器派生Unicode坐标、derived_v5_wire及revision_evidence逐项校验，未知或错映射拒绝。UI明确坐标为服务器定位，不当模型直接输出，不修原wire。V3/V4/V5兼容保持。consumer按原turn协议分别要求v5/v6对应confirmation AgentVersion，不接受跨版本child；逻辑取消沿既有保守范围。

15项Node工程测试通过，本地vue-tsc --noEmit exit0。摘要与当前四文件SHA见docs/evidence/weekly-builder-20261110/a/v6-consumer-summary.json。A没有重投owner02/case02，没有Chrome或模型调用，不计V6真实规划或产品链准入。

## 干净新建direct-start前端接线

父冻结新observed合同后，新增精确认领的start parser/组件及专用单测。新planning_protocol显式v5/v6分支保留完整semanticTurn，旧legacy turn解析不变；原request、身份、派生目标、新建revision及持久协议绑定。已观察协议保存于最小恢复marker，首次未知不猜当前env，GET/cancel不重新解释旧start。语义turn存在可打开原会话；cancelled不自动跳转，须明确点击打开。保留原slash/managed通路和旧取消文案。

新6+旧5共11Node通过，直接vue-tsc --noEmit exit0；当前三个文件SHA及证据见docs/evidence/weekly-builder-20261110/a/direct-start-consumer-summary.json。本切片未改原四consumer文件、共享BuilderAssistant、后端或Contract，没有Chrome/模型/业务调用。实际干净用户全链仍待父/C验收。

## 原文保留与零派发墓碑统一

父最终批准专属startup_zero_dispatch_v1 marker后，start取消与通用语义history共用强约束：原UUID/start前缀及input摘要、baselineNone、当前来源身份/派生目标/agentrevision0、无managed request/PARENT/preview、明确logical_only/physical_stop=false/creates_run=false/not_dispatched。缺marker、generic失败或404不能当未派发；普通v5/v6取消仍true/unknown。页面分别显示可证未派发与准入未知，取消后只允许显式打开会话。

启动仅以trim作非空检查，实际发送完整原始字符串并按raw.length限制，保留首尾空白。28Node联合通过（history16/new-start7/legacy-start5）、直接vue-tsc exit0，最新七文件SHA和记录见docs/evidence/weekly-builder-20261110/a/start-history-zero-summary.json。没有Chrome、模型或业务请求；产品整链未因此通过。

## Direct start本地结束等待复核

本次核对发现原direct-start切片已具备“结束等待并核对原搭建启动”控件和abort-only handler，无需重复实现。新增专用测试执行组件实际提取handler，确认原pending/protocol不变、sequence不递增、无remember清除或新派发；源码核对按钮位于busy禁用表单外，AbortError保留原请求，由GET/cancel继续。13项start新旧Node及类型检查通过，摘要与三文件SHA见docs/evidence/weekly-builder-20261110/a/direct-start-local-wait-summary.json。未运行Chrome或模型，不作为真实交互验收。

## 当前授权资源选择与模板来源合同只读建议

本节为父要求的只读设计，不修改共享或生产文件，不读取C独立输入，不运行模型/Chrome。依据当前builder_model_profiles、builder_create_model_profiles、builder_planning_context、semantic preview/template_application与前端模型卡片核对。

### 当前真实限制

当前目录已经给当前人提供可验证模型profile（内部alias、harness、完整运行配置、固定模型revision/manifest）和scope/context摘要。前端“读取可运行本地模型”“用于本次提案”卡片也能从目录填入配置；这是平台资源来源，不是人类原话。

但是V5/V6 extraction仍要求四字段都显式set/keep，并且新建的model_alias/harness/config必须定位在人类原文。因此普通需求即使清楚要求“选择当前可用本地模型”，仍可能被要求回答内部alias、执行内核及JSON。semantic preview虽已有模板新增项独立确认，但只在先拿到完整四字段候选后追加缺项，不能解决这三个字段根本不来自原人类原文的问题。

不能让服务端为了适配旧wire伪造人类quote/offset，不能把目录字段塞进source_bundle后标成human，也不能将模板填充说成模型按原文提取。V5/V6原失败与合同必须保留。

### 最小通用来源合同

建议新增显式“授权资源选择提案”合同，版本编号由父冻结；它是既有精确原文提取的独立分支，不隐式放宽V6：

1. human_intent：使用当前完整human来源的ref/唯一quote，表达用途、回答风格、所需能力及明确选择/保留意图。不要要求用户在原文里提供内部技术值。
2. observation：服务端在当前用户/tenant/目标/revision下真实发现资源；为有限候选给出不可伪造的resource/profile引用及当前context、Schema、template、model锁摘要。模型只选择引用，不输出alias/harness/权重路径/派生配置值。
3. proposal：模型可建议采用某当前profile或提出业务必要澄清。资源引用必须属于本轮实际观察集合；无候选则明确不可用，多候选且用途无法区分才请人选择产品卡片。不把“唯一候选”解释为已经授权保存或执行。
4. materialization：服务端按冻结profile/模板合同生成完整候选，字段逐项记录来源。model_alias/harness/运行config标current_authorized_profile；用途/原文人设标original_human；模板人设/默认配置标platform_template；保留项标explicit_baseline_keep。资源名/ID不是人类原始引用，不能混用sourcekind。
5. human_confirmation：页面分别显示原文需求、资源/模板建议及完整差异，用户明确采用后生成原有待保存action，再按原保存确认/CAS执行。该确认使“本次完整候选表达了我的意图”成为持久witness，不反向篡改成“这些值原本都在人类原文中”。

最小字段来源证据建议包含：target_path、origin_kind、original_human_ref（存在时）、current_observation_digest、profile_ref/template_digest（存在时）、baseline_ref（保留时）、derived_value与derivation_policy、candidate_digest。所有引用由服务端原始观察重建，不接受浏览器提交一份自造目录/模板作为证明。保存前当前人重授权、当前目录/Schema/model锁与配置revision再次匹配，撤权/变化使旧提案失效。

来源合同可以扩至tools/Skill/knowledge/data，但本周先限定已经交付的一套文本profile，不顺势扩大工具执行质量范围。工具none/inherit/selected仍沿当前契约；“选择某工具”不自动授权调用。

### 本周最小用户体验

普通用户只说用途和需要的行为，例如公开合成的助手目标。平台实际发现当前可用资源后，助手提出“建议使用当前可用的本地文本模型与运行模板”，展示产品名称、适用范围、限制和人设建议来源；用户可以采用或另选。alias/harness/锁摘要放到“技术来源详情”，不用复制进聊天，更不让用户手写JSON。

人设若已经由用户明确提供，原样保留；若只给用途不足以确定关键行为，只问面向人群/回答方式等业务问题。也可使用已有固定产品人设模板并清楚标“平台模板建议、待你确认”，但不能把它当原文。首切片无需引入任意模型生成的人设文本；如后续允许生成，应另标model_suggestion且仍以完整候选人工确认，不伪装为human source。

当前“单独提议的模型运行配置”应扩成完整资源/模板建议卡片，而不只是追加config缺项。卡片先说明“来自当前授权目录，尚未保存或执行”；用户明确“采用当前资源与运行模板”后进入现有完整候选/差异确认。现有“我已核对完整四项配置”仍可复用，但“原文绑定配置预览”必须对该新分支改为“需求与当前资源组合方案”，逐字段显示原文/资源/模板/保留来源。

### UI与接口影响

- 当前严格V3–V6解析分支保持；新资源提案使用显式协议及origin_kind验证，不能在V6分支跳过四字段原文校验。
- BuilderSemanticIntent增加资源建议与来源说明，以及独立采用资源/模板确认；详情中的内部alias/harness只读可见，不要求输入。
- BuilderModelProfiles既有模型卡片与applyLocalTargetProfile可以复用资源候选/兼容检查，但它当前只是填本次手动编辑，不能自动当语义witness。需父共享服务统一生成带来源的候选和原action。
- direct-start返回新规划协议后仍按原request/会话自动交接；恢复必须使用原持久资源观察及提案，不因当前env或目录变化重解释旧结果。
- 资源不可用/冲突是服务端当前检查结果；模型业务澄清是原问题，两者保持分开展示。

### 独立验收建议

新普通语言场景不包含内部alias/harness/config JSON仍能提出有来源的当前资源方案；人类实际确认后真实保存且表单一致。另验无资源、多个不确定候选、撤权/Schema或模型锁变化、旧模板witness、伪造resource ref、用户拒绝建议、partial修改保留扩展与unknown不重投。不要在原已消费失败上补技术字段重跑，不以卡片成功代替自然语言提案与真实保存。

建议父冻结最小新合同后再认领UI实现；本节没有更改生产源，未将建议登记为已实现。

## V7当前目录选择与独立模板来源消费

按父新显式V7合同，前端严格区分原人类字段、select_resource目录值、template_pending新config空对象和待明确采用的运行模板。模型只选择引用；内部alias/harness/config来自当前核验目录，在只读详情展示，不能冒人类原话。完整模板新增项须全部列示，原intent/template checkbox门槛保持。start/recovery/child/cancel显式支持V7，旧V3–V6保持。

A公开合成工程fixture由当前父Contract与纯make_preview生成，不读取C输入。首轮32/33因消费假定存在父已移除的private derived wire而失败，原日志保留；改为真实literal/keep记录的内部校验投影，原模型wire及资源值不修。最终33Node/type exit0，无Chrome/模型/业务；摘要见docs/evidence/weekly-builder-20261110/a/v7-consumer-summary.json。

## 当前本人评测白名单产品入口

按父新认领，在AgentLifecycle.vue增加“本次本人核对用户令牌”“只读核对当前本人评测主体”“将已核本人加入本次评测白名单”。只采用B当前Runtime核验的精确schema及原target/user/tenant，subject从服务端读取，不拼op字符串；用户明确点击只填本页allowlist，不发发布请求或授予权限。独立令牌发送即清空，复用perform忙锁，身份/目标/卸载清候选并阻迟到响应。原0%预发布、质量和确认框保持。

新增weekly-evaluation-principal.test.mjs的3项工程测试通过（含执行实际提取的GET/加入handler），全Console vue-tsc exit0；摘要/两文件SHA见docs/evidence/weekly-builder-20261110/a/evaluation-principal-ui-summary.json。无真实endpoint、Chrome或模型调用，不标产品准出。

当前最终组合：V7来源/模板、direct-start及本人评测主体入口共36项Node在同次当前源码通过，Console类型检查exit0；V7最终候选仅允许原人设/模型/执行器及明确列示的模板新增项，不得静默替换。当前七文件SHA和命令证据见docs/evidence/weekly-builder-20261110/a/v7-principal-final-summary.json。初始工程失败保留，真实浏览器/模型/endpoint链未在A执行，生产源已告知父/C冻结。

## 本人卡双宽度身份与忙锁只读复核

本人卡已由父挂真实路由；A仅只读源码与C通用UI driver，不读C判据JSON或盲原文，不重复36Node或申请模型/浏览器。

- 布局：卡片没有新增固定宽度；全局section min-width:0、p overflow-wrap:anywhere，长主体code继承可换行；窄屏label/input max-width:100%。1440/390是否实际无溢出仍须浏览器确认，源码推断不计视觉PASS。
- 现C driver仅在最终Builder页面检查1440/390总文档scrollWidth并截图；没有分别覆盖独立发布页390、在途busy和切换身份。这些是未验覆盖，不改driver或假称通过。
- 忙锁：本人GET复用perform，busy进入locked，令牌输入/核对/加入及原发布参数均禁用；同会话嵌入面板childBusy沿原外层规则传播，不以选择作为授权。
- 清理：发送前清独立令牌；op user/role/tenant、selected目标变化、storage/focus身份不符及unmount清本人候选/令牌，abort旧请求；sequence/generation/row/current scope阻止迟到采用。
- 已明确填入的allowlist属于本页发布意向，卡片清理不将其解释为现身份授权；新身份仍需原页面重新应用/核对及服务端发布重验。A未宣称整个旧发布工作台的所有状态都由新卡清理。

本批任务出口：WK-03/07前端来源/历史/澄清/模板确认/直接启动与consumer恢复、本人白名单衔接均已有实现及Node/type工程证据；WK-05/06受管执行由父/B负责，A不代签整体完成。WK-08/09真实新自然语言链、WK-11本地RAG、WK-12撤权/未知/取消/身份真实交互、WK-13双宽度/可访问性仍须父/C独立执行。V7 06真实length/fields字符串失败由父保留，不凭36Node提升真实规划准入；新V8仅准备消费方案，未改生产分支。

## V8紧凑可逆wire消费

父保留06真实length/字符串失败后新增显式V8，A按最终edits字段m/q/p/s/r/h严格重建派生v7 wire，检查mapping policy、派生摘要形状及derived_wire_is_model_output=false，再沿原V7资源/模板来源校验。各字段human ref独立，不能根共享或省略推断；raw V8保留，UI明确长字段由预先合同映射而非模型输出。start/recovery/取消及确认child显式识别V8，旧V3–V7不变。

A公开多turn工程fixture由父纯Contract生成，persona引用历史human、资源与模板引用当前human，无C原文。最终40项Node/type exit0，首type null收窄FAIL保留；当前八文件SHA及证据见docs/evidence/weekly-builder-20261110/a/v8-consumer-final-summary.json。无Chrome/模型/endpoint调用，06重投0，不提升真实准入结论，源码已通知父/C冻结。

## V9未核验配置请求语义角色政策消费

父保留07真实V8合法JSON但全unresolved/extract被严格拒绝的原失败后，新增显式V9。A仅按最终合同将V9 wire的protocol显式映射为V8，要求derived_v8_wire完全相同、摘要形状有效、derived_v8_is_model_output=false和固定role_policy；随后沿未放宽的V8来源/资源/模板校验。UI明确configuration_value只是模型对配置请求的未核验语义分类，不是人类确认/当前权限/动作授权。原unresolved/extract不修补，仍有拒绝反例。

新启动/恢复/取消及matching v9确认child保持版本绑定，旧V3–V8不变。当前44项Node同次通过、Console vue-tsc exit0，八文件SHA见docs/evidence/weekly-builder-20261110/a/v9-consumer-final-summary.json。A未调用Chrome、模型或真实endpoint，07重投0；纯Contract公开工程fixture不作真实模型准入证据。源码已告知父/C冻结。

### v9 revision2 对象键稳定映射
仅新v9校验contract_revision=2与object_key_policy，派生v8递归排序对象键，保留语义数组及原始v9 wire。当前纯合同生成夹具，真实JSON排序读回重绑定一致；编辑键排列与错误派生数组反例验证。46 Node PASS，vue-tsc exit0。首反例错误要求evidence顺序拒绝的测试失败日志保留，已按既有按field匹配合同修正。证据见a/v9-revision2-summary.json。无模型、浏览器或业务执行；旧08结果不变。

### 原会话URL导航工程首验
父统一Chrome真实运行首FAIL：选择器误写System Prompt，实际产品label是系统提示词；HTTP已读取原session和baseline，未到候选导航。保留a/session-url-http原失败。仅新测试选择器已修正，生产不改；待父新目录重跑，不消耗native模型case。

### 原会话URL导航工程最终检查点
父统一真实Chrome第三轮PASS（4.5s），实际BuilderAssistant与Vue Router，已保存会话HTTP夹具；产品URL进入候选导航shell后page.goto原URL，原会话/保存人设重新打开，同session GET两次，全GET、无模型无写。首选择器与第二conversation夹具遗漏失败保留。证据a/session-url-http-final-summary.json及session-url-http-03/session-url-http.json。本检查不代替真实保存发布或1440/390产品验收；生产与测试源现冻结。

### TXT-N03真实产品失败只读复核
公共live与original-failure.png显示：start/intent/save/只读child/debug登记/执行各1，实际输出事件GET200；产品“持久调试输出与证据”展示真实输出并可展开事件，执行完成不冒质量通过。目标输出不符后driver原地停止，未固化/回归/预发布或放量。来源与独立模板确认、保存、parent/child只读回执以及真实调试输出有实际UI覆盖；本case本人卡未走到，1440仅失败长截图，390及完整1440/390最终链未验通过。未读盲判据、不改源、不调用模型或浏览器。

### 产品核心出口新切片
已读状态/主线计划、原型调试输出/固化与发布质量闸门及acceptance console.debug.01/05。completed原实际输出旁提供人工核对说明，不判答案FAIL/通过；原ack/ledger/可编辑source/非其他目标忙/未知约束后，明确仅清本页输入、令牌并聚焦，保留原回执，无网络、保存或自动执行。质量失败仍保留身份/版本绑定报告，补下一步与原Run入口；已保存区提供原会话产品URL重新打开。29定向Node和types通过，首测试误期望错snapshot返回null（实际严格parser拒绝）保留后修正；Chrome工程与C独审待父统一，真实模型/业务未执行。SHA与日志见a/product-exits-summary.json。

### 四出口之NL必要多轮驱动准备
按新授权阅读当前状态、原型调试/固化/质量闸门与acceptance相关项，仅认领新weekly-builder-nl-multiturn-live.test.mjs。使用C先冻WB26-NL-MT01，通用clarify/create/save/update(明确replace+3keep)/save/finalchild/最终target/新回归报告/10→0。所有Console与Runtime业务响应先原text wx归档再parse；credential回显仅脱敏档并拒绝继续，首业务与每步派发wx，失败不重发。初始clarify无Agent基线/待确认动作；update来源必须当前correction人类原文唯一quote及span，supersedes精确基线ref。schema native0预检1PASS/live1SKIP，C/B静态审查中，未启动Chrome/模型/owner或任何业务。当前v9rev2、旧N01—03不变；未作产品或模型通过声明。SHA见a/nl-multiturn-driver-prepared.json。

NL驱动定稿：已适配C预冻三消息/initial-final persona与oracle/input canonical hash；schema预检1PASS/live1SKIP。B/C指出后台GET导航中止不能误杀业务链，现关键take/显式GET仍严格原文落盘后parse，旁路失败单记incidental_unknown(path/status/error)，credential回显始终独立阻断。三原规划parent只读events原文归档并按provider response ID+完整raw canonical去重，必须对preview原raw；无独立raw记unknown而不从model.request ticks推算native次数。最终SHA与日志已更新prepared JSON，待父lane与C readiness，不提前称产品通过。

### MT01原失败与future驱动nullguard
父唯一owner原首请求HTTP200为unknown，semantic_preview=null、provider_result=null；原driver先读preview.source_bundle导致TypeError，没取得原Runtime events。owner已清理，不重投、不补造原native证据。原6760源码独立留存。future driver改从packet.binding.bundle核source，先读并归档原parent events后，对无preview明确停止。实际handler注入unknown回归/schema2PASS/live1SKIP，原SyntaxError测试失败保留。A自有公开工程fixture合法clarify wire纯bind+实际make_preview通过（不是MT01原wire，不证明其Runtime/模型正确），真实unknown原因仍待父后端取证。WK03长输入、WK07同revision表单/旧pending更正失效、WK09真回滚等exceptions不因本次driver修补消失。证据a/nl-mt01-nullguard-summary.json。

### 合法clarify真实Runner native0定位
新增唯一services/runtime/tests/test_semantic_clarification_runner_a.py，复用现有signed context/SQLite客户端但独立engineering消息与合法clarify，不读取/重建MT01原native。实际RunInput、Runner、Broker、签名当前source、Harness._decide受控wire+usage走discover→record→terminal completed，candidate=None、decision=clarify、仅1 planning Run且无target保存/confirmation。1PASS（2.55s）/native0；日志a/nl-clarify-real-runner-native0.log。连同A纯binder+actual make_preview与父ConsoleSQLite后半测试，仅证明合法clarify的软件路径存在，不解释MT01 unknown实际原因。MT01实际1440未知页可见原request只读恢复/逻辑取消，未显示成功；390与多轮链未验。

### 新公开clarify单次诊断D02软件准备
父指定新独占weekly-builder-clarify-diagnostic-live.test.mjs，C先冻独立短缺persona输入WB26-CLARIFY-D02。仅一次实际UI start（wx拒重发）；由原packet读取原run/events，两个只读GET独立归档状态/原text/非200或网络error，之后才触碰preview判据与原raw/modelerror。观测捕获与语义预期分开，不保存target/创建targetRun/质量发布，不借新诊断替MT01准入。schema1PASS/live1SKIP、nodecheck通过，尚未执行浏览器/模型；C独审中，父统一lane，RAG/RB不被此准备抢占。证据a/clarify-d02-driver-prepared.json。

### 真版本回滚驱动独立只读交叉审
审C新weekly-builder-version-rollback-live.test.mjs通用路径：每版表单/会话/来源与CLI验证/候选发布/报告/放量均用动态version，无Q01遗留固定v1（最终回滚目标1为冻结设计）。同Agent两版各自新target/新回归/独立报告与100%发布，解绑旧route handler，原产品session URL恢复；实际POST版本1/rollback后核版本2退役与Runtime路由1，审计agent.rollback/actor/before/after匹配后端当前shape。未发现必须修改的接线阻断；未执行/未改C源，工程/实际通过由父独立记录。

### 原受管规划私有证据产品读取
D02取得合法clarify，但通用Runtime GET正确404私有隔离，原诊断不完整保持。父新GET Console原session/turn runtime-evidence重验当前身份/assignment/原packet并server-signed inspect，A新增严格parser/产品按钮，latest与历史原轮可用一次token读取，unknown/nullpreview无须先有preview。top无新Run/不授权；runtime.creates_run=true仅描述原Run。原canonical输入见证parse结构深等原binding，并以原UTF8文本sha核input_digest，保留0.0/大数字词法，非JS重新canonical。raw/errors仅details展示，读取不改原未知/consumer锁、无新推理保存。32Node+types通过，原v5缺省版本与unknown/错身份/protocol/flags/seq/异步scope反例覆盖。future NL/D02仅planning父改受控GET，旧源码快照保留；首替换脚本误匹配测试内字符串与handler regression缺join注入失败已保留并修正。未Chrome/模型/旧案重投，新NL-MT02待C冻结/父lane。SHA与证据a/planning-evidence-summary.json。

### 当前工程组合最终复验
只读复审B AgentBuilder.go原草稿导航例外仅精确当前scope/target/revision且管理角色、无dirty/unknown，身份/忙锁先执行；go不发请求，save仍显式validate1..3及原权限、CAS/挂载token约束，未发现绕保存。planning UI的原canonical witness不JS重序列化，绑定原packet/版本/身份/run，并异步后复核scope；未知/consumer锁不解除，raw/errors仅details文本，401/identity清旧内容。11文件94Node PASS+当前console types exit0，无新模型/浏览器/业务。MT02真实派发313cab源码全字节单独保存，future1a7f仅旁路1500ms有界drain且严格关键原文不变；父SIGTERM自有Chrome释放原finally、原live正常PASS/cleanup事实分开保留，未改原live/oracle。摘要与当前SHA见a/current-final-engineering-summary.json。RB01旧组件hash无字节快照的已知差异继续如实记录，不补造或重跑native。


### 第47节：旧语义提案更正与Unicode边界
持久语义pending不再显示旧手动提案的“继续修改”入口。先查看完整配置并明确取消，再按同身份/会话/原action与digest一致的cancelled回执提示重新描述；未知/409不放行，不把未保存candidate作为baseline。新candidate仍须独立人工确认含义与保存，新action才可进入revision8；原action从未被UI确认。父实际Chrome中文最终工程1440/390 PASS（10308ms），包含旧取消→新candidate→新intent→人工save、实际四步表单full4严等、原session返回、2000/2001原文、digest漂移/409/unknown/身份清理；C独立390最终2PASS。均为实际SFC/Router+公开拦截HTTP，无模型或真实服务业务准入。原fixture/selector/scoped样式编译失败全部保留，03修复测试样式隔离，非改共享生产CSS。
实际view_image核最终六图：revision8新人设终态/原session入口、2001提示与禁派发、未知取消锁在1440/390未见明显横溢或截断。中文最终未截取消成功/新确认/实际表单中间状态图，仅DOM动作证明；后续Unicode工程已补这些stage capture，不将终态图冒中间视觉验收。
追加发现JS UTF16长度与服务端Pydantic码点长度不一致，经父授权新增纯Array.from计数helper，用于semantic/start/legacy三入口与legacy input.message回执。保留原文，仅trim判非空，不normalize、不改语义span/协议/权限。Unicode/BMP/组合字符与现有组合59Node PASS、types exit0；新emoji2000/2001三入口原文严等+同一新确认保存流程待父统一Chrome。旧中文PASS与原源不变；当前八件精确read_bytes/write_bytes/readback快照见a/section47-unicode-final-source/source.json，独审与范围见a/section47-a-engineering.json。RAG实际质量NO_GO独立保留，不据本UI工程提升全周任务或完整R2。


第47节Unicode最终补验：父exec23158退出0/Chrome PASS9288ms，1440/390三入口emoji2000/2001及原文严等、新candidate/intent/save/full4同r8/原会话返回均通过；新增取消成功/候选/新保存前/实际表单中间图已actual view_image独核，未见横溢/裁断，长原文确认卡需滚动风险单列。59Node/type0与最终八源SHA/字节快照、清理范围见a/section47-a-engineering.json。父新record政策选择只读独审无当前入口阻断：默认/互斥/明确policy与profile及身份清理正确，4合法profile+5阴性、既有23Node native0通过；发现知识页通用route helper会丢V2r2 revision，但当前页面只生成V1且新组件直接传config，不作为当前record阻断。未来route扩展须携带或拒绝revision，完整报告a/rag-record-selection-independent-review.json。未动父共享源/未起模型，RAG质量NO_GO保持。


父追加授权后，已修知识交接revision隐式丢失：A独占rag-agent-flow.ts仅严格承载URL中的V2 revision2，旧省略链接兼容；未知值、跨policy、重复数组、缺绑定明确拒绝。父编码端携带revision、来源读取核revision等值。4种V1/V2r1/V2r2/record roundtrip及阴性与既有组合34Node PASS，最终类型exit0；首新roundtrip暴露编码尚缺字段的FAIL保留。仅hint/绑定，无UI改动不重跑Chrome，无模型/业务写。最终A源码SHA454966e7…985fbb1与快照见a/section47-revision-handoff-final-source/source.json；旧独审发现已标修复，不把旧复现脚本冒当前passing gate。


### Typed新政策前端实际工程独核
A独占新weekly-builder-typed-quality-profile-http.test.mjs，按父typed-record-canonical-nli-v1/-quality-typed-v1显式选择合同，用B公开雁湖19天native0/fakeNN产物经真实TSparser校验后挂actual Assistant/RagProfiles/FaithfulnessEvidence+Router，正确scoped编译。HTTP原body先wx归档再parse；精确templatePOST无revision、默认V1不默换、错revision/旧policy回复拒绝、扩展保留、identity清旧、apply不保存均在1440/390实际控件通过。父Chrome36080退出0/PASS5854ms。actual view_image四原图可读无横溢，派生声明不冒原句/对完整回答NN/原文分歧仅审计清晰；完整候选JSON采用28rem内滚动，截图不代表同时可见所有候选，DOM严断保留全部内容。无模型/业务写、不把fake分数当真实准入；实际D04/RAG质量另归父/C证据。报告a/typed-quality-profile-engineering.json、最终7件精确字节/源SHA在a/typed-quality-profile-engineering-final-source/source.json。A无生产源码更改。
