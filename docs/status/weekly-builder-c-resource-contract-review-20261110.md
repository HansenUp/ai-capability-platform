# Builder授权资源与配置派生来源合同独立评审

2026-11-10，C独立只读设计审查。适用下一显式协议候选；不是实现或模型准入。v5/v6协议、摘要、旧响应与失败不改。本文不包含15个独立盲测的原文、期待值或专用补丁规则。

## 结论与本批最短范围

可以允许模型根据当前用户真实授权目录选择资源，但必须将“人类选择意图”“目录中的资源值”“模板提出的运行配置”分开保存与展示。要求所有最终字段都逐字出现在人类消息，会把自然语言建设退化为填技术JSON；允许目录来源不等于允许模型任意生成资源或取得权限。

本批最小切片建议仅既有可执行本地文本profile和明确工具none，复用原保存、Run、质量与发布链。不要顺带扩selected工具完整质量、全部Skill/RAG或远端目标。旧完整目标继续留能力矩阵；不兼容能力明确澄清，不能为套模板删用户要求。

## 三层来源及建议输出边界

| 层 | 可提供什么 | 不可证明什么 |
|---|---|---|
| 原human意图 | 人设原文、约束、要求发现/选择资源、明确无工具、变更与保留意图 | 不等同资源已授权、机器ID、模型可执行或质量通过 |
| 当前授权目录 | 精确资源/profile引用、版本或可变声明、model_alias/harness、支持模式、必要绑定摘要 | 目录选择不是用户原文，不授予后续执行权限 |
| 显式模板提案 | 当前profile运行所需的typed参数及新增/变更/删除diff | 不是模型从原文直接提取，不自动保存或成为执行批准 |

模型可输出小型选择计划：每个变更的意图来源ref/原文quote、动作类型、目录choice_ref及明确keep/supersedes。不要让模型重抄完整资源JSON或底层运行参数。目录不存在的choice_ref不能通过；不能将自由文本alias、客户端自报当前目录或模型口头“已获授权”当选择结果。具体键名和Schema由父冻结，本文不宣称接口已存在。

采用执行profile作为耦合资源单位，防model来自A、harness来自B、关键配置来自C拼成无法执行的候选。模型选择一个profile后，服务端只按事先版本化合同从其真实typed描述派生机器值，并为每个字段/路径记录来源及映射政策。模型输出、服务器派生和用户确认三者独立。

明确无工具的自然语言意图可在新版本输出中声明typed语义枚举，保留原意图quote及未验证语义性质；服务端按已评审政策映射tools=[]。这不是“原文已含JSON”，也不能泛化成任意JSON猜写。缺少意图、存在冲突或只见示例时澄清，不补来源、不从assistant代答。

## 当前目录合同的不可省略项

1. 目录由真实当前human/tenant/目标授权查询，包含支持范围、严格Schema、资源/profile版本与canonical摘要。每个choice_ref绑定完整目录项和作用域；短ref碰撞拒绝。签名只能证明服务来源，不证明持续授权。
2. 完整原human/assistant历史保留；可选值来源仍限合法human链。assistant建议可以帮助理解，不能变成用户要求选择或确认的来源。重复quote不选第一个，需明确定位或必要澄清。
3. 目录选择要求原人类存在相应选择/发现意图。用户明确固定资源时不得改选更方便的；“不要工具/不要知识”等否定约束不能因profile默认而消失。模型语义解释仍是未经验证的声明，展示完整方案供人确认。
4. profile派生必须固定到真实目录值及映射政策；可变远端声明保持可变标识，不能假装不可变revision、旧本地pin或生产资格。凭据不进入prompt、对话或审计正文。
5. 目录choice和模板新增分开：最终full4候选及每个来源都可核验；模板需单列用户确认，不得覆写已明确字段。冲突阻断；所有默认新增也要显示。不能在服务端或浏览器偷偷merge以获得看似完整的配置。
6. 配置更新保留原未改扩展，keep必须明确并绑定fresh baseline；更正记录supersedes。若只接受完整replacement，不得静默补键；若新批允许有限typed patch，必须另冻结适用路径、null/数组/删除、冲突、未知扩展及兼容政策。

## 保存与真实受管循环

规划前、意图确认前、保存前及实际执行前重新核当前权限、profile摘要、Schema、目标revision与配置来源；旧目录撤权/漂移使原提案和witness失效。不可仅凭之前签过的目录或观测回执放行。CAS及原保存请求持久回执复用现有服务，模型无confirm/approve/save权限。

新合同通过真实Runtime AgentVersion/Run/runner/ToolBroker发现当前资源并生成选择计划；禁止在Console内部helper调用完后补一个descriptor冒受管执行。原Run终态后的人类结果消费继续parent/action关联新Run，原状态保持。Unknown先读回原账本，不自动重投；不得把已完成保存回执当下一动作授权。

目标模型与规划模型不同绑定；任何目标Run、固化、实际新回归、报告和发布仍走当前执行模式适用的质量链。本地文本参考一致性不冒事实正确/NLI，配置正确不能自动取得发布资格。

## 模型预算与复核出口

原文不截断，当前目录按声明支持范围完整提供；输入超限或所需资源未出现在可信目录时预检拒绝，不暗中删候选。小型choice_ref/意图quote保留512输出预算，不让模型重复完整运行参数；输出length、坏JSON、错ref、额外字段或Schema漂移原样失败，不二次解析修补。

独立工程反例至少覆盖：合法单profile选择及显式模板分离；无/多候选需澄清；未授权/跨租户/伪ref；发现后撤权/Schema漂移；用户固定资源或否定约束冲突；assistant/样例冒意图；旧基线/错supersedes；原config扩展保留；模板覆盖用户字段拒绝；未知保存只对账；v5/v6原wire与摘要不变；实际runner/Broker与签名回调工程链；真实UI完整方案与模板分别确认。

这些都是通用判据，不取独立盲测期待值来写实现。工程通过后先新公开诊断一次验证模型胜任度，再以原冻结产品场景做表达性预检；当前不能表达的场景保持未消费，不改原文/期待值或加技术JSON来降低标准。通过新合同评审不等于产品链通过；须在页面真实保存→目标Run→显式冻结→新child回归→匹配报告→人工灰度及真正版本回滚分别验收。


## 06 原失败后的 compact v8 通用评审（未实现验收）

06 原始响应 1952 input / 512 output、finish length，fields 为转义字符串而不是合法结构，严格拒绝。不得解析修复该字符串、替换来源或重投同一输入来覆盖失败。v7 合同与15个独立场景保持冻结。

拟定 v8 compact envelope 可降低重复输出，但必须为新显式协议，原 wire 与 system-derived v7 wire 及两摘要同时保留；v7 unchanged binder 再校验，系统派生不能标作模型原始输出。根 source_ref 只作显式默认 human；每 item h=null 或缺省才使用根 ref，非 null 精确选择当前 scope 内 eligible 历史 human，不允许自动最新消息。每项 m/q/p/s/r/h 严格类型与模式枚举，未知键拒绝，edits field 名唯一且只四项；缺项只能澄清，不能补 keep。根 resource_ref 仅在明确 resource/template 模式消费，不隐式授权其他字段；纯 literal/keep 须为 null。literal null 只能派生值，不能凭空制造原文 quote 或绕过 v7 来源约束。

必须覆盖跨 turn 来源、歧义 quote、伪造资源/过期 scope、keep 基线、supersedes、update config 保留、缺字段必要澄清、非 object/stringified edits、未知 mode/keys 和原 wire 不可变。公开合成的长度工程检查只是预算预检，不能证明真实 native 可在512输出上限完成，更不能据此宣称模型准入。


### v8 独立工程复验

首批36 PASS / 2 FAIL保留：r 为对象/数组触发旧委托中的非受控 TypeError。父仅加强新v8 envelope/edit 类型前置，冻结v5/v7不修改；C新增根非法类型反例。最终v8独立47项通过；v5/v6/v7/v8合同与真实runner/Broker组合148 PASS（含四版本各自 parent+child 工程链，非148个产品场景）。v8 original_wire 原样、derived_v7_wire/system-derived及摘要断言通过，签名上下文与确认child作用域保持。原v5 contract digest仍匹配冻结值。

证据为 `docs/evidence/weekly-builder-20261110/c/v8-final-engineering.json` 与对应JUnit；纯工程范围，native0、页面操作0、独立盲case0。可解除本次compact接口工程阻断，不能据此宣称模型准入或产品通过。原v7 UI driver尚未改v8，真实UI lane仍不自动开放。


### v9 角色语义与授权分离独审

公开07父报告失败为2639input/418output/tool_calls、紧凑JSON有效但extract全部r=unresolved，原响应不修复/不重投。v9仅新增通用角色说明并显式协议映射：configuration_value描述人类请求配置赋值、保留、选择资源/提议模板，仍是未验证模型角色判断；example_data/unresolved不能extract，歧义只能实际clarify。来源真实性、当前授权、人类意图和模板批准仍由独立原流程负责。该说明不依赖盲场景或其oracle，不自动给模型角色赋真值。

C新独立35项+真实runner9共36 PASS，v5—v9合同/Runtime组合184 PASS；严格拒绝四字段任一unresolved/example_data提取、缺角色/伪资源/伪来源，必要澄清不产生候选。原wire、derived_v8、derived_v7分别保留，system-derived标志及摘要通过；v8冻结digest精确匹配。Ruff/UTF8/NUL/AST通过，证据 `docs/evidence/weekly-builder-20261110/c/v9-final-engineering.json` 与JUnit。native/页面/盲case均0，不能当模型或产品通过。


### v9 revision2 对象键顺序修复独审

公开08父报告Runtime completed且配置正确，但Console JSON roundtrip后提案绑定失败，原503/unknown及取消保留。JSON对象键顺序不具语义，v9 revision2仅对派生v8对象采用canonical JSON排序再展开，不修改模型原wire/raw，不更正08。旧v5—v8摘要不变；08原v9完整模块/摘要单独存档。

C新增24种edits键排列与sort_keys DB roundtrip反例，逐项比对derived_v8/derived_v7、revision_evidence、candidate与来源/派生digest稳定，原wire插入顺序保留。v9独立59项及真实runner9共60 PASS，revision2/政策标志明确断言。证据 `c/v9-revision2-engineering.json`/JUnit。driver加入revision2/object_key_policy门槛；safe-readiness与预检新摘要重新冻结，revision1副本保留，尚未授权任何盲case执行。


### v9 显式named tool请求独审

公开09父报告447tokens/finish stop且content为JSON、无tool_calls，原失败不转换/不重投。仅v9请求明确named tool_choice并把策略绑定provider声明/canonical AgentVersion，属于匹配原native gate的请求修复，不减少响应约束。

C真实Runner/Broker通过实际ExternalValidationClient+MockTransport截获v5—v9 HTTP请求，旧5—8不含tool_choice，9仅含指定record_semantic_extraction_v9。named请求若返回content-only JSON仍真实Run failed、无提取工具派发，原raw content保留且运行清理通过。最终v9Contract59+Runtime20共79 PASS，Ruff/AST/UTF8/NUL通过；证据 `c/v9-named-tool-policy-engineering.json`/JUnit。所有真实响应仍须native tool_calls/原arguments，不构造call；native/产品/盲case均0。新公开诊断及产品owner须同时核当前provider named策略，不能仅复用未变的semantic contract digest证明部署一致。


### C-BLOCK-TEXT-TARGET-01：目标答案错误的来源链与证据缺口

归档saved persona逐字匹配冻结oracle；保存full4的canonical SHA与prepare/execute/result snapshot_digest一致。只读代码链从snapshot.system_prompt到detached AgentVersion、runner complete(agent,history)、prompt_parts首个system ChatML未见漏传。真实debug result与持久text一致但答案错误，因此不能将失败归为UI驱动，也不能仅凭现source将根因确定为模型能力。

原fixture已清理，未留prepare请求文本、RunInput或完整Runtime model.request promptSHA/CLI文件，必须明确原现场证据不足。下一最短工程gate只用新公开数据、真实draft SQLite/runner但patch _generate捕获格式化prompt并返回sentinel，再pure假_run核CLI-f文件与flags，native0；验证persona/user/ChatML/manifest无替换。工程通过不证明模型能力，不能重投N03或改oracle。未来driver须先保留原Run只读事件再断言答案，以便真实失败也有输入摘要。来源SHA/精确缺口与验收出口见 `c/txt-n03-persona-chain-review.json`。


### C-BLOCK-TEXT-TARGET-01 native0 工程核查结果

新独占test_local_generation_persona_chain_independent_c.py两项首次通过：真实DebugAttempt/SQLite/签名身份/runner/complete执行到mock _generate，捕获完整ChatML persona+原user及锁manifest，并核RunInput与model.request promptSHA一致、未创建发布/隐藏Agent。另纯fake _run实际读取临时-f原文件并核offline/no-conversation等flag，完全不启动tokenizer或模型。Ruff/UTF8/NUL/AST通过，证据 `c/persona-chain-native0-final.json`/JUnit。

此结果缩小当前软件传递链疑点，但不证明历史N03实际prompt、不证明模型服从persona，目标语义阻断仍OPEN。driver现先记录actual answer、只读归档完整原Run events并persist，再检查fresh/manifest与exact答案；只改善未来失败证据，不补N03，不解锁已消费case。原N03执行源码快照保持，未启动任何新场景。


### 固定候选03暴露的测试工件依赖修正

原native0测试虽fake _generate/_run，但validate仍调用真实verify_model，工作目录有权重时通过、独立归档缺权重时409；因此原测试不足以证明工件独立。固定候选03失败保持。仅改C测试fixture：verify_model显式fake并每次核expected manifest，返回公开lock spec副本；weight root强制不存在临时路径，结尾断言未创建；_run仍硬拒真实进程。当前2 PASS，Ruff/AST/UTF8/NUL通过，新证据 `c/persona-chain-artifact-independent-final.json`/JUnit。未改生产、driver或criteria，待父snapshot04固定候选复验；不补N03历史证据。


### 新三核心交叉独审与D01真实结果

C独跑B14+C3共17项native0工程通过：新实际CLI双摘要/真正argv与外部manifest/output/usage校验，runner独立原回执及Run/requestseq/agent/version绑定持久化；无receipt的旧fake不补造。C用于browser的独立receipt verifier18项通过：还核所有event同Run/连续seq、唯一created/normal done、原initial/request message hashes、独立saved full4配置摘要；完整Runtime snapshot仅外部实际提供才比，不猜锁字段、不冒读取RunInput。A新出口3项定向独跑通过，6源码SHA与作者summary吻合；其Chrome为父执行的GET-only组件证据，不是完整产品链。

D01 revision2唯一真实direct complete已由父执行；C独立审原冻结文件/输入digest/公开prompt UTF8字节、canonical字符串摘要、公开锁manifest/artifact/argv和receipt外部绑定，46in/4out，原输出精确等于SYS_READY_A，记PASS_PUBLIC_BOUNDARY_ONLY。无Run、服务业务或UI，不能证明原N03实际prompt或根因，也不是通用人设/模型准入。原stdout/tokenizer ids仅hash未独立复验，来源SHA是当前结果后捕获，不冒独立派发前source归档。证据 `c/public-target-D01-revision2-independent-audit.json`。

公开FORM-Q01按父在D01前决定复用其预冻persona/user/oracle，不依结果换输入；新场景明确public而非盲准入。当前driver后段hold所需fixture_sha256/plan_save_debug_pass字段尚待A最终就绪，未生成readiness、未执行。业务必须表单人工保存→同对象真实Run→明确固化/冻结→新回归child→匹配eligible报告→人工10/0，0%及撤回不冒真回滚。原N01—03全部保持，不重投、不改oracle。
