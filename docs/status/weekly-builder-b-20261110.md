# B路启动核对与最小实施建议

2026-11-10。范围WK-04/06。当前只读核对，未修改生产代码，未执行模型/网络/服务。精确文件认领仍待父确认与WK-02冻结。

## 已有真实基础

| 业务动作 | 当前实际实现 | 边界 |
|---|---|---|
| 注册/启动受管Run | runtime/api/builder_managed_runs.py:start；execution/builder_managed_definition.py | 当前内部规划模型版本，与远端semantic v4入口不同 |
| 决策与工具执行 | harness/builder_managed.py:ManagedBuilderHarness.run_turn发ToolUseEvent；runner→ToolBroker→builder_managed_bridge.execute | 已有真实循环基础，不需重造runner |
| 当前资源发现/候选 | console_api/builder_managed_tools.py；builder_multiturn_* callbacks | 只读/候选，明确不保存、不确认、不发布 |
| 提案与人工保存 | builder_conversation.finalize→builder_sessions.create_proposal；builder_sessions.confirm→draft_service.save_draft | 当前人确认，来源guard/CAS/Action与草稿写入原事务，执行方唯一 |
| 保存丢响应读回 | builder_sessions.read_receipt | 只读，不派发；Action完成不等于新一次批准 |
| 语义成功链 | builder_semantic_service_v1.make_preview及intent/保存guard | 模型只提取，不生成真实受管Run/Broker轨迹 |
| 工具模式 | runtime/quality/tool_configuration.resolve | 省略继承legacy echo，[] none，非空selected；plain-text质量不接受继承或selected |
| 文本模板兼容 | builder_semantic_preview_v1.build_preview；builder_model_profiles.profiles | 只支持当前固定本地standalone模板；tools非空/RAG/Skill等冲突时澄清，不删字段 |

## 必修缺口

1. WK-04需把当前候选的tools模式、资源当前授权与执行/质量适用性清晰投影，尤其新建无基线不能将省略的legacy默认解释为合法继承。不能改旧Runtime默认，也不能把selected支持范围扩大为真实文本执行支持。
2. WK-06缺少当前远端语义成功候选与受管Runtime动作之间的统一可验证路径。已有内部受管循环仍是旧模型与NO_GO范围，不可直接用其工程测试继承远端模型成功。必须父选择显式新协议/版本适配，而非更名descriptor。
3. 原受管规划Run在完成提案后结束，人工确认仅更新Console Action，没有把完成回执作为原Run结果或关联后继工具结果的路径。采用“显式parent/action关联的新Run”符合本周计划，但需先冻结最小只读read_confirmation_result工具、绑定原Turn/Action/候选摘要/目标及当前授权，不能声称同Run恢复。
4. 不建议把save/confirm工具交给模型，也不建议在Broker里再次保存。唯一写入继续builder_sessions.confirm→draft_service。后继Run只能读取人类原动作结果，并且无默认下一步执行权。

## 建议的最小实现与文件认领

B可独占新增文件，暂不写入：

- services/console-api/src/console_api/builder_execution_preflight_v1.py：纯候选工具模式与支持范围预检，拒绝无基线inherit；生产调用接线归父。
- services/console-api/tests/test_builder_execution_preflight_v1.py：旧省略、明确none、selected/未知/非法模式及基线绑定。
- services/console-api/src/console_api/builder_confirmation_observation_v1.py：只读原Action/Turn/当前目标确认结果，校验原候选摘要及当前主体；返回明确pending/completed/conflict，永不保存/确认。
- services/console-api/tests/test_builder_confirmation_observation_v1.py：跨租户/撤权、旧Action、篡改摘要、未完成/完成、目标已更新、原丢响应只读读回。
- services/runtime/src/runtime/execution/builder_confirmation_result_v1.py：无模型调用的严格只读回执校验及显式parent/action关联合同；父决定新受管工具注册点。
- services/runtime/tests/test_builder_confirmation_result_v1.py：原Run/Action/候选/目标篡改拒绝与无副作用结果校验。

上述路径是建议而非已获写入授权。若父选择直接复用现有函数，减少新文件并调整认领，不建立平行状态机。

## 父共享前置

- 确定WK-06如何接远端semantic v4与真实Runtime：在现有受管版本注册明确新适配，原local版本不变；需共享Contract/定义/Harness入口修改时均由父统一。
- 冻结只读确认结果工具的输入/输出、精确Action绑定与新Run parent/action证明。显式说明新Run而非同Run；不需要给模型confirm/approve权限。
- 新端点路由、原Action确认后下一步卡片接线、Runtime版本/registry/API和必要迁移归父。默认不需要新DB状态表。
- 单模型lane所有真实执行归父，B定向测试仅纯函数/本地ASGI/注入decide的工程证据，不冒真实模型准入。

## 定向验证建议

先验证纯候选预检及原Action读取的权限/CAS，再用注入决策的真实runner/Broker工程链证明发现→候选→人工Action→读回；最后由C用冻结新独立场景在父单lane下实际模型/真实UI验收。WK-04与06分开标实现/工程验证/真实产品验收，任一阶段不能替代后者。

## 首切片实际交付

父确认WK-02冻结及六文件认领后，已完成上述六文件。纯preflight保留旧工具默认，只投影当前配置形状支持/阻断；Console observation读取原Session/Turn/Action和目标，并在二次身份检查后使用独立短会话重取整套绑定及目标，拒绝中途变化；Runtime消费校验只接受经父桥实际验源的completed观察和显式新Run/parent/action绑定。所有结果均不授予后续动作权限。

工程定向50项通过、1项既有Starlette弃用warning；Ruff与6文件UTF8/NUL/AST检查通过。证据为`docs/evidence/weekly-builder-20261110/b/targeted-tests-final.log`、`ruff.log`及`source-checks.json`。

C首审发现二次身份检查后忽略目标新revision的TOCTOU，现已修复并补4种中途变化测试。追加测试文件曾出现非法UTF8/NUL导致collection失败，原失败保留`targeted-tests.log`，按原文本重写后重新验证。没有模型、网络、路由、注册或业务写入；当前产物仅工程首切片，等待C独审/父接线，不能当最小真实受管循环已完成。

定向命令：

```sh
PYTHONPATH=packages/contract/src:services/console-api/src:services/runtime/src .venv/bin/python -m pytest -q services/console-api/tests/test_builder_execution_preflight_v1.py services/console-api/tests/test_builder_confirmation_observation_v1.py services/runtime/tests/test_builder_confirmation_result_v1.py
```

## WK05父接线的只读定位与建议

C独立复审50项和新增4个并发反例通过。以下为下一步设计定位，未改上述六文件或任何共享生产文件，未运行服务或模型。

### 当前严格边界

- `runtime/api/builder_managed_runs.py.Binding`只接受既有`managed-builder-input-v1`字段；`start`使用`definition.current_version()`、`canonical_fields()`、`runner.persist_run()`和`RunInput`，`_decode_stored/_owned/_view`均绑定原始消息与事件摘要。
- `builder_managed_definition.canonical_fields`硬编码`decision.builder_model14.manifest()`，`resource_pins/native_protocol_pins`和多处版本allowlist绑定旧本地模型；不能给远端semantic-v5沿用旧14Bmanifest/native pin或自动把旧version默认为新协议。
- `ManagedBuilderHarness.run_turn`实际发`ToolUseEvent`后由runner/ToolBroker执行，工具返回后进入下一轮；它只在`finish/clarify/refuse`结束时输出terminal。原Run提案后完成，保存发生于Console人类确认，不存在原Run等待确认状态。
- `builder_managed_bridge.load_binding`对RunInput的键集合、定义摘要、created事件、tenant/subject/rollout、AgentVersion精确匹配。只在HTTP Start中加parent/action而不持久进原RunInput及事件，无法构成关联证明。
- `builder_managed_tools.ToolRequest`及其`execute`回调目前只读/候选；原`authorize`对planning Turn校验不能直接授权一个已completed Turn上的后继Run。
- 当前semantic服务`confirm_intent`用`semantic-{tid}`请求ID及`turn.result.action_id`，而首切片observation只接受`conversation-{tid}`、`turn.result.proposal_action_id`和真实`turn.input.managed_run.run_id`。不能伪填managed_run或改请求ID复用；父需为显式新版本定义严格兼容分支，旧协议保持不变。

### 共享改动的精确落点

| 文件与函数 | 父需补的最小职责 |
|---|---|
| `console_api/builder_semantic_versions_v1.get/of_turn`及Runtime semantic协议注册 | 新v5显式注册，不改v3/v4摘要、witness或默认历史解释 |
| `console_api/builder_semantic_service_v1.plan/confirm_intent`或新版本服务 | v5真实受管规划入场，存真实parent Run/definition/protocol/input摘要；新版本提案关联语义Action并保留原intent/保存CAS |
| `console_api/builder_managed_client.plan/rpc/control`或新显式消费者 | 当前人JWT＋短期server proof请求；新规划/消费协议分别解析；旧local模型的资格与pins不继承 |
| `runtime/execution/builder_managed_profiles.py`及新decision/profile模块 | 单独`managed-builder-semantic-v5`或同等明确命名，锁工具schema、semantic合同和远端声明；不得硬套`builder_model14`接口制造本地权重证明 |
| `runtime/execution/builder_managed_definition.canonical_fields/tool_definitions/initial_messages/matches` | 新版本固定只读发现/提案/确认结果工具allowlist；配置与RunInput绑定phase及parent/action信息；旧版本输出逐字保持 |
| `runtime/api/builder_managed_runs.Binding/start/_decode_stored/_view/_enabled` | 新协议严格phase discrimination；planning与confirmation_consumer分别校验；新RunID≠parent；父Run存在、同主体/租户/会话、completed和候选一致；幂等同ID只读复用 |
| `runtime/harness/builder_managed.ManagedBuilderHarness` | 新profile显式分支；planning真实远端语义＋Broker发现/提案；consumer只允许读取原Action结果后终止，不能自动调试/发布 |
| `runtime/execution/builder_managed_bridge.load_binding/authorize_binding/execute/validate_response` | 新binding持久校验；`read_confirmation_result`参数来自原RunInput而非模型任选；当前主体授权＋purpose-separated proof；验源后再调用consume |
| `console_api/builder_managed_tools`专用新回调或新私有router | 校验当前人/Action/Turn/target和新Run proof，调用只读observe；新语义Action分支须严格验证v5真实parent/witness，不能宽松接受旧无Run语义结果 |
| `main.py/router`、共享Contract、Console入口/SDK | 父统一接线与状态卡；确认完成后明确“读取原确认结果”，不默认授权新业务操作；必要迁移仅在既有JSON绑定不足时新增 |

`runtime/loop/toolbroker.py:execute`已有受保护Builder分派至`builder_managed_bridge.execute`，`harness/registry.py`已有managed-builder注册；如果复用同Harness且`definition.matches`正确，两处原则上无需新增捷径。不要另造直接HTTP helper绕过Broker。

### 建议的调用序列

1. 父先冻结v5 planning/consumer两种不可变输入，至少绑定tenant/user/session/turn/目标/version/semantic_contract_digest/definition_digest及源bundle摘要。规划phase不存在parent/action；消费phase必须具备真实parent_run_id/action_id/payload_digest/candidate_digest/saved_revision及其证据来源。
2. 当前人通过Console v5入口创建原Turn；Console用JWT＋server admission proof调用Runtime新显式规划版本。Runtime用原runner持久化真实AgentVersion、Run、RunInput和created消息摘要，然后通过Harness/ToolBroker真实发现资源与生成候选。
3. Console核原规划Run结果及来源后生成待确认Action。人工intent与save仍走原确认/CAS服务，唯一写入方保持`builder_sessions.confirm→draft_service`；模型没有confirm/approve工具。
4. 用户明确读取确认结果后，Console为同会话创建显式consumer新Run，传入从原Turn/Action取得的父子绑定；Runtime独立核父Run和入场proof，持久RunInput并执行`read_confirmation_result`。不要以普通continue prompt或模型自报RunID取代关系。
5. Broker回调Console，请求proof包含新RunID、定义摘要、call_id、原Turn和Action等全部绑定。Console先核proof及当前human，再fresh读原Action/目标；语义v5的观察分支必须验证其专属witness，不能只判断`semantic-`前缀。返回脱敏状态和摘要。
6. 如要求双向签名，响应增加独立purpose的短期proof，覆盖新RunID/call_id/definition/完整observation摘要；Runtime验response proof并与immutable expected及当前Run绑定一致后，才向`consume`传`origin_verified=True`。`origin_verified`绝不能是HTTP body或模型字段；self hash不能代替认证。
7. 只将confirmed result放入原ToolResult事件，consumer明确结束且`same_run_resume=false/authorizes_actions=false`。后续调试、固化、回归、发布继续用户显式产品操作，重新核权。

消费phase可以是版本化固定工具策略，不必再次发模型请求；必须标明这是受管回执消费，不是新模型规划或通用自主工具决策。父planning Run仍须有真实语义模型与真实Broker轨迹，单独的consumer Run不能反向证明semantic helper成为受管规划。

### 资格与验证顺序

先软件验证新版本严格绑定、历史v3/v4/旧managed版本不漂移、拒绝签名/参数重放/跨租户、父Run非completed或无candidate、旧Action/target变化、当前权限撤销、新Run与parent相同等。再以注入decision工程真实runner/Broker测试证实工具链；它不证明模型胜任。最后父单lane+C新冻结场景做一次实际远端v5规划、人工保存、consumer真实Run/UI链，分别报告planning与消费证据。不借R03旧报告、本地14B旧资格或纯helper50项证明新链通过。


## 签名回调服务第二切片

父批准新增`builder_confirmation_bridge_v1.py`及对应测试，并批准修改原观察/消费四文件。当前已提供真实本地ASGI私有router（父挂载）、purpose/direction独立请求proof、当前人身份与双读原账本、完整响应签名，以及Runtime `consume_signed_response`实际验源入口。HTTP输入不接受`origin_verified`。

请求body为child_run_id、parent_run_id、action_id、payload_digest、candidate_digest、agent_id、version；路径绑定sid/tid。请求packet为`builder-confirmation-bridge-request-v1`、purpose=`confirmation-observation`、direction=`request`和完整body；响应`builder-confirmation-bridge-response-v1`、direction=`response`、完整binding/observation均入原HEADER签名。请求/响应不可互换，原child/parent/Action/target变化拒绝。

semantic v5分支仅接受显式协议注册与真实`semantic_managed_parent_v1`；该绑定必须同时存在input与原人类witness，匹配原合同、原source bundle、模板新增后candidate及原Action。旧无Run语义v3/v4不降级接入。旧conversation Action分支保持。

83项工程测试通过，含真实SQLite账本→本地ASGI签名请求/响应→Runtime验源消费的一条链；没有创建真实Run、没有Harness/ToolBroker或模型执行，不能称最小受管循环通过。8文件Ruff/UTF8/NUL/AST与SHA检查通过，证据为`b/signed-bridge-tests-final.log`、`signed-bridge-ruff.log`、`signed-bridge-source-checks.json`。首轮追加文件再次出现非法字节导致collection失败，保留`signed-bridge-tests.log`；改用整文件UTF8文本写入并重新检查通过。

下一步由父挂载router和真实Consumer Run/Harness，C独立复审当前签名服务；仍不得用本地ASGI软件验证替代真实模型/产品准入。


第二切片角色绑定补严：请求及响应均把`operator_role`纳入签名，Console用当前`op.role.name`验证原packet，Runtime从子Run不可变绑定传入角色并严格匹配响应。它防止篡改X-Console-Role从ADMIN提升为TENANT_ADMIN绕过assignment；父已批准接口补充。`request_packet`和`consume_signed_response`均要求显式operator_role参数。

最终角色版85项通过、1既有warning，8文件Ruff/UTF8/NUL/AST/hash通过。最终证据`signed-bridge-tests-role.log`、`signed-bridge-ruff-role.log`、`signed-bridge-source-role.json`；83项为前一未补角色版本的历史证据，不混作最终摘要。已通知父与C按角色版稳定源集成复核。


## 父集成只读审查

角色版签名桥与父新`runtime.execution.builder_semantic_managed_v1.execute`的packet/consume字段当前兼容；Console新`consumer_packet`能从真实v5原Action构造固定新Run，POST先持久issued再rpc、GET只inspect的方向正确。未改父共享代码，未运行模型/浏览器。

已向父报告的必须关注项：

1. Console `consume_confirmation`只检查回包state/phase，尚需像extract一样完整核RunID、phase/version、tenant/subject/session/turn、input摘要、creates_run/authorizes_actions、consumed结果parent/action/当前Run。验签证明来源，不保证它对应本次请求；GET也应统一使用同一验证器。
2. 完成receipt的UPDATE未检查rowcount；CAS失败后不应仍宣称结果已持久化完成，应明确冲突/unknown出口。
3. 旧semantic.cancel在planning且preview尚无时拒绝取消，且返回creates_run=false。v5已真实创建受管Run，不能沿用该事实。普通Run cancel又明确拒绝platform-builder前缀，因此需显式新逻辑取消/签名Runtime停止路径，晚结果拒绝，并保留物理停止未证的状态。
4. 新Runtime inspect在结果读取/签名前未如start重新刷新当前human，建议统一边界。
5. Harness缺usage时用0默认值，ExternalValidationClient并不强制usage。缺失/非法用量不能伪称0并满足token预算；应保留unknown或拒绝不可信计量。

这些是只读审查发现的剩余接线风险，不表示已经被修复。C正在独立运行无native真实runner/Broker工程链；父继续共享修复及Console源/回执集成验证。


## Consumer投影及未知恢复定向验证

父已补完整consumer结果验证、saved_revision匹配原bundle.scope.agent_revision+1、完成receipt rowcount检查及401/403保留。B新增唯一测试文件`services/console-api/tests/test_builder_semantic_consumer_projection_b.py`，28项通过，Ruff/UTF8/NUL/AST/hash通过。覆盖原Run/input/session/turn/tenant/subject/phase/version与flags、内层parent/action/Run/revision类型与异正值；SQLite已持久issued后丢RPC响应、重复POST拒绝且不重投、GET仅inspect、not_started不派发、身份撤销不伪unknown、完成receipt CAS竞态拒绝。RPC为受控替身，不是新Runtime/模型证据。

证据`b/consumer-projection-final.log`、`consumer-projection-source.json`。父revision修复先于首次测试完成，因此first.log同样28PASS，没有新模型或隐藏失败可标通过。

model_versions只读复核：新`managed_remote_synthetic`分支避免了旧14B模型pin误用，validate_publish继续拒新Harness，原atomic pin门槛保持。建议额外核auth_required并区分confirmation只读无模型阶段；version_evidence为新status单独投影remote声明，不能称local_manifest。上述仅向父反馈，未改共享文件。


## 显式semantic模型版本边界验证

父已补auth_required与remote_declaration evidence。B新增独占`services/runtime/tests/test_builder_semantic_model_version_b.py`，26项通过、1既有warning，Ruff/UTF8/NUL/AST/hash通过。planning准确记录managed_remote_synthetic、可变声明、NOT_QUALIFIED和不可生产发布；confirmation明确model_called=false且无provider声明。伪config/alias/version/harness/tenant/tools/pin、无auth、prod、gate关闭以及legacy flag均不能绕过专属验证；canonical两phase仍被validate_publish原atomic模型发布闸门拒绝。测试只注入合成provider声明，无native/network。

证据`b/model-version-final.log`与`model-version-source.json`。父补丁先于首次测试，因此first.log同样26PASS；旧真实runner失败继续由C原样保留，本单元不覆盖其事实。


## 公开真实模型诊断启动前核对

只读核启动owner，未运行服务/模型或修改共享脚本。发现并向父报告callback变量不一致：verify_s12仅在RUNTIME_BUILDER_MANAGED=1时设置随机Console的旧BUILDER_CONSOLE_CALLBACK_BASE_URL，新core原读RUNTIME_BUILDER_CONSOLE_URL默认8083。父已补显式新env优先、旧env回退，并计划用RUNTIME_BUILDER_MANAGED=1获取真实回调、BUILDER_MANAGED_RUNTIME=0避免旧v25 descriptor资格检查。

最短必要前置：

- 只通过`local_validation_env.load_model_env`加载明确外部合成服务配置，不执行shell source或打印值；RUNTIME_EXTERNAL_VALIDATION_ENABLED与RUNTIME_EXTERNAL_SEMANTIC_VALIDATION均为1，三端origin必须已有独立EGRESS_ALLOWLIST授权。
- 直接verify_s12 owner不自动生成BUILDER_CONTEXT_PROOF_SECRET；父wrapper在同进程生成短期随机secret，仅运行期使用，不写日志/报告。Node旧启动器自动生成不等于直接Python已具备。
- 文本诊断可使用`--serve --browser-info <私有路径> --r2-next --r2-mainline --r2-isolated-quality --r2-governed-draft`并保持真实迁移；新v5不依赖旧`--builder-conversation`。若使用旧参数则须满足governed-replay等全部CLI前置，但不能借旧descriptor证明v5准入。
- 本地target profile仍由current_context读取真实锁及可用性；先只读确认model-profiles available=true。此读取不调用native，但缺本地文件会阻断远端规划入口，应保留前置失败，不能改profile假可用。
- 文本诊断设BUILDER_PLANNING_RAG_CONTEXT=0、R2_BUILDER_CANCEL_FAULT=0，不加载无关RAG/故障注入路径，不改质量门槛或legacy flag绕过验证。
- owner创建metadata前umask077，记录自有PID/端口/资源及到期清理；metadata含合成JWT，不输出内容。模型lane仅父占用；C盲测不消费。
- 旧semantic-provider预检只固定v4；父将新增签名v5预检，不把旧预检成功计v5模型准入。

诊断只消费新的公开工程输入并保留原请求/响应；不得脚本替代产品人工intent/save、固化/评测/发布等业务步骤。仅证明实际规划执行及来源时，应明确其范围，不能称整条用户UI业务链完成。失败不重跑旧输入凑通过。


## 原Run admission与inspect独立边界测试

新增独占`services/runtime/tests/test_builder_semantic_admission_b.py`。当前21例18通过、3失败、1既有warning；Ruff/UTF8/NUL/AST/hash通过。测试实际本地JWT、请求/响应HMAC、API路由、Run/RunInput持久与read-only inspect/provider，driver明确替身，native/network为0。覆盖body/role/session篡改、精确idempotency、原rid禁止换phase/role、新child须completed planning原父与同context、inspect异人/异turn拒绝、provider不建Run。

三个失败均为应受控拒绝的入场边界，却因api.start直接load_binding抛ValueError变500：不存在父；具有合法bob完整source/JWT/HMAC却复用alice原rid；bob新child引用alice父。已向父报告，生产冻结期未修改共享；首失败保留`admission-first.log`，更完整反例保留`admission-second.log`。`admission-source.json`记录现测试摘要。未将失败改标通过。

另按父新v6任务，将观察helper的semantic分支限定为原turn显式v5/v6，依各自registry合同核preview/binding/parent/witness，不能只换协议标签。对应观察测试v5/v6参数化34项通过，证据`observation-v5-v6.log`，Ruff通过；未改原v5合同或重跑旧真实模型失败。


## clean start协议持久化独审

父计划新增nullable startup_planning_protocol与Console0018迁移。建议NULL只保留原legacy语义，不回填当前默认；新Session提交前持久精确协议，所有GET/重复POST/取消按原row解释。Session已落库但Turn/派发尚无的crash仍unknown，禁止GET或重复POST自动调用模型；取消创建原协议tombstone，晚响应不得复活。

特别注意给PlanInput新增optional协议字段可能因model_dump默认None改变旧intent_digest；旧无字段请求须保持旧wire摘要。规划选择不能先跟随当前env再读startup协议，应优先原绑定；源重验/CAS需检查绑定未漂移。前端恢复以权威GET原协议为准，旧缓存缺字段仍只读恢复，未知版本不得自动降级legacy或丢弃原requestID。

已向父提交7项最小测试建议：旧迁移NULL/摘要保留、派发前crash、默认漂移、显式协议冲突、并发一次claim、无Turn取消与晚响应、未知刷新及身份隔离。未改父DB/迁移。

admission旧21项在父映射修复后已全部通过，证据`admission-after-parent-fix.log`；原3FAIL保留。新增provider v5/v6/unknown参数3项，前两项精确返回对应合同且无Run/native，未知版本当前未映射ValueError导致500；首FAIL保留`provider-protocol-first.log`，父待补503。没有重试或消费真实模型场景。


## clean start测试准备

按父新任务，新增独占`services/console-api/tests/test_builder_semantic_start_b.py`，准备11个参数化工程场景；当前仅Ruff及UTF8/NUL/AST检查通过，未运行，等待父startup列/handler及0018落地。覆盖v5/v6协议钉住、旧NULLlegacy摘要、派发前crash/默认漂移不重投、显式协议冲突、并发一次claim、原协议取消tombstone、延迟真实handler拒绝晚派发、身份撤销与跨用户恢复。前置替身只写clarify，无模型；取消竞态显式禁止进入context/provider。

静态准备证据`b/startup-tests-prepared.json`。未将测试准备标为通过或业务链完成；未改DB/迁移/父handler。


## startup执行及admission补验结果

父字段/0018/handler落地后，startup首跑2PASS/9FAIL，保留`startup-first.log`。原因是测试夹具仍默认旧v4路线，却显式请求v5/v6；服务正确拒绝未启用路线。只将测试环境显式启用对应协议后原11项全过，未改产品或原断言；后补contract精确摘要断言与3个协议/合同漂移拒绝用例，最终14项通过、1既有warning，Ruff/UTF8/NUL/AST/hash通过。证据`startup-final.log`和`startup-source-final.json`。

父已将admission缺失/异主体父绑定与未知provider协议映射为受控HTTP拒绝。B最终24项复验全通过、1既有warning，证据`admission-final.log`、`admission-source-final.json`。所有先前FAIL日志保留，不将软件复验泛化为真实模型准入。此次没有模型/浏览器/服务启动。


## 真实产品UI owner启动前只读核对

按父更正不新增低影响env透传的镜像静态测试，也不改共享fixture。现Node owner白名单未含`CONSOLE_BUILDER_SEMANTIC_VERSION`和`RUNTIME_BUILDER_SEMANTIC_PROTOCOL`；父将仅增加这两key，实际owner两者都显式v6，防止Console默认v4与Runtime默认v5分叉。`load_model_env`仅加载RUNTIME_EXTERNAL与EGRESS，故两协议key需启动wrapper显式设置，不能误认为.env加载已覆盖。

保留旧兼容：RUNTIME_BUILDER_MANAGED=1取得真实随机Console回调，BUILDER_MANAGED_RUNTIME=0不触发旧v25 descriptor资格；文本BUILDER_PLANNING_RAG_CONTEXT=0，R2_BUILDER_CANCEL_FAULT=0。Node仍按原模板启用formal质量及本地RAG/生成能力，不改旧CLI依赖/模板/门槛。

Node已生成进程内随机proof secret、最终metadata0600、Vite envDir为独立临时目录；RUNTIME_EXTERNAL秘密仅透传子进程，不改为命令参数或前端env文件，不输出值。旧start缓存没有协议时仅靠GET恢复，得到权威v6后再绑定；显式协议冲突继续409，不以变更默认修旧请求。

真实UI前先核只读provider返回v6合同及版本、model-profiles当前可用、source/consumer回调loopback、formal gate和新冷迁移0018；这些不消费模型或盲case。C的TXT-N01未消费事实由C保留，B不读取原盲输入、不起模型/浏览器/服务。


## startup pin CAS实际反例

新增独占`test_builder_startup_pin_cas_b.py`。父初次修复后首跑13通过/1失败：坏Turn合同读取受控409、cancel与初次plan的pin/contract/intent/message/pending preclaim SQL变更均阻断，不产生旧协议tombstone或Turn；但context await期间独立session将原v6pin改成合法v5+digest后，仍进入Runtime dispatch adapter。测试在adapter替身处终止，无真实模型/网络。原FAIL保留`startup-pin-cas-first.log`，源码准备摘要`startup-pin-cas-source.json`。

已建议父在context返回后和managed_request持久CAS中绑定原startup snapshot与当前session revision/pending；source callback、最终结果、确认保存还需核原startup pin与turn协议，source bundle本身不含该pin，不能仅凭history摘要判定其未变。未修改共享源码。

## 当前授权资源选择接入建议

现v6是原文引用提取，不能直接改其语义让资源名从目录派生。建议新显式合同先只覆盖当前可验证本地模型模板：在真实discover工具结果中提供精简、作用域绑定的resource_ref（绑定target/version/current catalog/profile/schema/manifest摘要）；模型只能从该列表选ref并引用原人类选择意图，不能生成alias/harness/pin或凭空补config。

服务端lowering由当前资源ref映射实际alias/harness/config，记录“目录派生”而非“模型直接提取”；用户原字段、派生来源与模板新增项分别可见。无工具文本模板的tools=[]仍是显式待确认新增项，不解释为用户原文给值。无法兼容工具/RAG/Skill保持澄清。

新候选继续原完整差异/人工intent/witness，witness绑定新合同摘要、资源观察/选择ref、当前目录/Schema/资源摘要与原请求；保存前重拉同用户目录并用原typed CAS拒绝撤权/漂移。最终保存仍唯一sessions.confirm→draft_service；来源选择不是授权，不新增模型confirm或写dispatcher。

规划模型输入必须实际包含该次Broker工具观察的精简目录；不能只在Console helper持有目录、模型未观察却声称模型选择。两种来源（human_span、authorized_resource_ref）的完成判据分别冻结，不借旧R03/v6原文extract成功证明新资源选择准入。B不读取C盲输入，以上仅合同建议。


## v7最后接线与原05计数独审

v7静态接线核对：Console registry、Start pin、service选择/source kwargs、当前source callback、consumer及观察；Runtime semantic_of/version_for/canonical定义/source kwargs/Harness/provider；Web preview/start/consumer解析均支持精确v7。SDK生成类型已含新private admission/provider/inspect路径，binding为字典承载extract_protocol；旧stateless semantic-extract仍仅v3/v4是兼容边界，不应为v7资源协议放宽。未发现需新增SDK高层公用Builder方法的当前主线阻断。

原native-public-05保留planning HTTP1/status503、Turnunknown/provider_result null，原request/run_id已记录但没有original-runtime归档。owner当时对private inspect非200未保存status/body，因此无法权威证明native0。原summary的unknown_until_run_evidence保持正确；缺baseline_values/refs属于源码因果推断，不得覆盖原计数。新增B只读复核JSON绑定原summary/history SHA，未改原05文件。后续应保留规划非200原响应、所有inspect状态/正文和安全错误；0 raw response不等于0 native dispatch。

当前owner脚本还发现默认--protocol v5未给global semantic赋值（只有v6/v7分支），可能在try前NameError；已向父反馈恢复默认导入，未改共享脚本或重投原场景。父已按建议收集后续inspect非200，并保持无raw时unknown。

保存前startup CAS新38例全通过；v5/v6/v7边界组合126例通过与该38例有重叠，不能相加宣称新增覆盖。独立源码/命令及历史fixture/原模型失败仍分别保留；本轮无模型、浏览器或服务启动。


## 本人评测白名单选择只读入口

新增独占builder_evaluation_principal_v1模块与定向测试，父负责main挂载，A负责产品明确点击。GET /builder/evaluation-principal仅接受唯一agent_id/version查询；复用capability_catalog._identity，以当前终端token在真实Runtime /v1/workbench/identity核验human主体、tenant与Console操作者一致，并复用_snapshot核当前目标assignment/版本。第二次身份与目标读取拒绝中间撤权/配置漂移；保护Builder目标拒绝。返回protocol/目标/tenant/user/subject/verified/source及selection_is_authorization=false，全响应no-store。仅选择候选，不创建Run、不写白名单，不代替发布确认或授权。

19项实际SQLite+本地HTTP mock边界全部通过（无服务/模型/浏览器）：正常主体且数据库无写、JWT拒绝、身份/tenant错配、终端类型、上游不可用、无assignment、缺版本、保护目标、缺token/低角色、query注入/重复、第二次读取撤权/目标漂移。首18PASS/1FAIL系测试错误断言不允许错误文案包含通用subject单词，保留首日志，改为不泄漏具体human主体；最终19PASS，ruff及UTF8/NUL/AST通过。证据evaluation-principal-first.log、evaluation-principal-final.log及evaluation-principal-source.json。接口稳定后已通知父/A/C；真实产品本人选择及后续发布仍待集成验收，不以此helper证明产品闭环。


## 本人路由OpenAPI与owner06等待收尾只读核对

父main已挂本人router。以纯导入app.openapi（内存SQLite，无服务/模型）核GET /builder/evaluation-principal存在，operationId=principal_builder_evaluation_principal_get，agent_id/version必填；当前scripts/export_openapi.py仅输出Runtime/Gateway，不导Console，故docs/api二spec无此Console路径是现有范围。200暂为未定型schema，token由Request读取不进入OpenAPI；若新增Console SDK生成需补typed响应，当前产品显式fetch不受阻。

owner06等待期间仅核源码，不触碰lane。Console RPC150秒异常由plan按原input CAS置unknown并503；owner165秒一般能随后取原history、signed private inspect及planning/unknown显式logicalcancel。若owner自身ReadTimeout或history/inspect异常，当前直接跳except/finally，可能未执行逻辑取消；最小收尾应针对唯一原session/turn只读对账与明确逻辑取消，绝不重发planning。cancel记录logical_only=true、physical_stop_verified=false；无法证明远端模型停止。

owner finally SIGINT等待25秒，再terminate等10秒；fixture自身三个线程最多各join10秒，父25秒有可能提前强停。第二次wait异常缺兜底且可能使summary写入跳过；private_resources_removed_on_exit无条件true不能独立证明资源清除。已告父保留实际cleanup日志、异常也写终态summary，若失去原私有夹具则保留unknown，不以服务退出冒称原Run或远端模型取消。未额外请求模型/服务，未改共享源码。


## v8边界测试准备与owner最小补丁建议

父确认06已有原Run failed、签名inspect200、model1、logicalcancel200及owner清理，保留该原始结果，不作额外请求。B独占startup/provider/modelversion/observation四测试文件增加精确v8参数，待父动态注册稳定后运行；compact映射正确性由C独立runner核验，B参数覆盖不冒称语义准入。原wire与系统derived v7 wire必须独立，不能将derived声明为原始模型输出。

owner具体最小调整建议仅供父实现：将唯一sid的原history/原Turn input内run_id签名inspect/原input_digest逻辑取消抽到cleanup_original；每一步独立捕获异常并保存HTTP状态、正文或异常类型，外层请求超时仍可做原请求对账，禁止重投plan。finally先保底写FAIL/unknown summary，再停止唯一自有fixture，SIGINT与terminate各bounded wait且最终TimeoutExpired也落cleanup_error，不使summary丢失；private_resources_removed_on_exit按实际目录/fixture清理证据判断，无法证明时unknown。logicalcancel与physical stop继续分开，不通过kill父服务声称远端终止。


v8父注册稳定后，四文件组合首次124PASS/1既有Starlette warning：startup pin、provider精确v5/v6/v7/v8/unknown拒绝且不创建Run、显式synthetic modelversion与旧发布拒绝、原Action observation版本及反例。日志v8-boundary-first.log、源码UTF8/NUL/AST/SHA记录v8-boundary-source.json；无模型/服务/浏览器。该124含既有重跑，不加到前述覆盖总数，不证明真实v8自然语言闭环。


## 周账本只读审查：WK03—07及周三/周五风险

未改共享17项账本。当前原始诊断：01/03为派发前失败native0；02 v5 strictFAIL/native1；04 v6previewPASS/native1但无完整产品保存链；05 planning503/native次数unknown；06 v7 strictFAIL/512、签名inspect200/原Runfailed/native1/logicalcancel200/owner清理。可写三条已验证原始native响应另加05unknown，不能写总体仅2、确切总数3或把05改0。当前无owned模型进程，v8等待C/A工程gate，不得借04成功继承v8准入。

账本过时字段：model_lane.last_case05/state waiting_v7、model_calls_this_batch2与latest_integration.actual_model_calls2；WK05.next_action仍待建profile/proof；WK04/06.active_slice与WK06.slice_note仍unwired50+4；WK07.active_slice仅旧v3/v4三Node/Chrome失败（须保留历史后追加当前状态）；startup CAS pending已被B38及边界124补验；03/05/06/07 blocker应从v7待注册更新v8工程gate及真实产品出口待验。不要删除旧失败或累加重叠测试数量。

WK03必要澄清/更正/完整来源仍待新真实场景；WK04配置形状/兼容纯预检工程已验，当前授权/Schema漂移须随整链核；WK05真实注册/runner/Broker/签名/CAS工程已成，native产品准入未成；WK06待真实人工保存后原parent/action关联新child权威读回；WK07待本人选择入口、真实保存同revision表单交接与更正失效产品验收。均不能仅按工程通过转completed。

周三11日18:00为高风险决策点：关键串行路径是C/A v8工程gate→单lane新公开诊断→冻结未消费产品case→真实保存/目标Run及确认child读回。不得通过并发模型或重跑已消费失败压缩。周五13日12:00仍高风险：账本08/09未验、10in_progress、11—17planned，周四15:00前还需RAG质量/发布、双宽度异常与固定候选；周五10/11/12的复现/独审/交付时间不可提前耗尽。建议维持已批准日期/范围，优先清关键阻断，周三任一出口失败按计划立即报告原失败和剩余路径，不暗用周末、不按日期自动完成。


## v9精确版本边界工程复验

按父稳定注册消息，B仅对四独占startup/provider/modelversion/observation测试增v9参数，共首次136PASS/1既有warning，ruff与UTF8/NUL/AST通过；日志v9-boundary-first.log及源码摘要v9-boundary-source.json。测试验证精确协议/contract/version、原pin/Action来源及受管模型发布边界，不证明新prompt角色准入或实际模型能力。未修改共享生产文件，未启动native/Chrome/服务；136包含旧版本重跑，不能累加为新增覆盖。旧v5—v8原始失败/协议记录保留。


## 产品owner准备（未执行）

独占新增scripts/weekly_builder_product_owner.py，仅准备。默认不加载.env、不启动进程、不消费case；只有明确--execute-case WB26-C-TXT-N01、当前公开原始signed v9 preview PASS（协议/合同/512由活fixture预检）、C safe readiness manifest才能进入唯一全新evidence目录。owner只hash criteria原始bytes不解析盲input/oracle，校driverSHA、原input/oracle摘要格式、attempts0、原dispatch marker不存在；fixture前与UI driver前两次重核防等待漂移。合同revision/digest变化必拒绝旧manifest/公开PASS，须C重发及父新gate。

执行时才load_model_env到进程，Node启动既有全profile/Vite且双精确v9、RUNTIME_BUILDER_MANAGED1/旧managed0/RAG_CONTEXT0/CANCEL_FAULT0、lifetime2400（Node计算token2700）、ready0600。仅GET非推理provider与target profile；业务操作全由C driver，owner不手工POST或补业务步骤。浏览器子进程不继承external provider秘密，Playwright仅解析既有安装（同console createRequire或显式--playwright-module），不下载。

异常/中断收尾有界SIGINT45秒/terminate15秒，保留脱敏fixture/UI原日志及summary；三服务端口关闭+自有直接进程退出与C browser receipt分开，缺receipt记unknown/overall false。profile只记录Playwright server.close合同证据，不冒独立路径实证；服务活着时不删对应目录。当前仅ruff、UTF8/NUL/ASTcompile和safe manifest hash静态核通过，证据product-owner-prepared-static.json，无wrapper/服务/模型/Chrome启动。C最终源码独审通过，A仍独审；此不证明真实清理或产品链完成。父后续负责host审批及唯一实际执行。


## v9 revision2 JSONsort边界与owner09只读复核

父定位原公开08：Runtimecompleted且模型输出正确，Console旧v9从compact对象派生数组时依赖对象键插入序，网络/DB canonical JSON排序导致严格binding失配。仅新v9 revision2显式canonical对象映射修复，08原始source/snapshot和FAIL保留，不追补通过；不改旧v5—8协议。

B运行父增强的真实Console source/SQLite保存integration -k v9，首1PASS/1FAIL，失败是运行时已载入旧位置序列断言，父同期已把共享测试改为field→kind映射；保存与更正plan本身均已成功，保留v9-revision2-sorted-hop.log。父随后确认稳定8PASS/2legacy skip，含显式模板consent/save/update，按父指令不重复重跑。B四独占边界只跑精确v9参数12PASS/124deselected，v9-revision2-boundary.log；这12是旧136切片，不相加。C独立revision2合同/runner60PASS另计其来源。

只读owner09路径仍新case UUID、新evidence拒覆盖、唯一一次planning POST；异常仅原session/request history与原input_digest逻辑取消，不重发08、不代办保存。产品owner要求当前revision2 contract+新C safe manifest+新公开nativePASS，旧08FAIL无资格；C新manifest已出但本路不执行。owner源码已冻结交C，后续修改需告父/C。当前无B服务/模型/Chrome启动。


## 原09无native工具响应与显式named policy工程核验

父公开09原始447tokens/finishstop、content-only无tool_calls为FAIL，保留不翻译/不修补/不重投。父新增client可选严格named tool_choice，仅v9 Harness传精确record_semantic_extraction_v9，旧5—8不改；该请求政策由canonical provider/API预检显式绑定，语义9revision2合同不变。

B独占新增test_external_validation_tool_choice_b.py：14项MockTransport首过，随后增5项真实生产provider_binding/canonical v5—9政策核，共19项。精确请求name/512、旧请求无key、上游400/422/503仅原失败无retry/fallback、content文本原样保留绝不补tool_calls、非法/未声明name发前拒；Harness仍需拒content-only。原modelversion/admission fixture旧无参数lambda改为protocol默认兼容，v9声明及expected精确named，providerAPI也核v9/旧版本差异。四组合121PASS/1既有warning，证据named-tool-choice-combined.log及source.json；父最初34fixtureFAIL保留，非生产回归。

产品owner同步加强公开gate目录provider-preflight.json与新实际GET.provider_declaration.tool_choice必须精确named，拒旧auto政策资格。owner源码改动已通知父/C重审冻结SHA，不以旧C静态审查冒称新源码冻结。ruff/UTF8/NUL/AST通过，无模型/服务/Chrome启动；原09继续FAIL，产品case仍未授权消费。


## TXT-N01真实UI部分保存与consumer未派发独立核证

owner01在Playwright安装入口解析阶段CalledProcessError，未启动fixture/Chrome，无端口与UI日志；保留preflightFAIL，不能称真实UI运行或Chrome清理成功。父owner02显式使用已安装入口后一次消费原TXT-N01：start1/intent1/save1，原草稿revision1真实保存，但driver在consumer GET200 not_started后未重新填token，disabled checkbox30秒超时；consumer无POST、无新child，整case DRIVER_FAILED/whole_case_accepted=false，不重投。

B只读独核19项：intent/save同原Action与payload/digest；Turn action/request/session/target唯一绑定；saved revision1及保存四字段等于人工确认候选；witness parent、Turn父及原managed request一致，source/candidate digest一致。GET request_issued=false、原Turn无consumer回执，因此没有新child可核签名结果，WK06仍未通过。Turn历史的saved:false不是本次保存权威，原Action completed/result是原保存回执。证据b/product-txt-n01-independent-review.json绑定原summary/live/browser-cleanup/UI日志SHA，不改原case。

归档owner报告三端口关闭、直接进程退出、fixture与owner私有资源删除；Chromium receipt三true来自正常ownedBrowser.close，profile仅Playwright合同证据/independent=false。B未额外请求API/端口，不冒称重新验签或独立profile路径检查；owner_cleanup与产品准出明确分开。临时DB已清，不能续原对象；后续C独立后段场景另冻结，不把重跑原case换名算通过。


## 新N02 owner准备及WK05窄准出建议

父授权全新N02对象后段场景，不重投原N01。修改owner前保留N01原源/摘要于b/product-owner-n01-original-source.py/json，原owner01/02运行目录不动。CLI明确允许N01/N02，prepare默认N02但不执行；selected case贯穿manifest.case_id、精确c-txt-n0x marker、WEEKLY_PRODUCT_CASE/LANE及browser cleanup receipt。只hash新安全manifest/criteria，不读新输入oracle；新N02 manifest静态hash一致，ruff/UTF8/NUL/AST通过，证据product-owner-n02-prepared-static.json。公开native10同当前合同/named policy资格可复用，不新增公开模型。尚无服务/Chrome/模型启动。

WK05可按原文窄准出：真实AgentVersion/原Run/待确认Action/原保存回执唯一绑定已由public10真实Runner/Broker及TXT01实际intent/save、B19绑定核证支持。建议仅标当前v9rev2+named policy本地合成共享接线verified_bounded，不声明完整循环或通用模型准入；后续共享源变化须影响重验。固定候选/干净复现分别归WK14/15，重复确认/冲突依既有工程证据及WK12，不自行增WK05原文出口。WK06的人工保存后child权威读回、WK07的同revision表单/更正失效仍未通过，应各自保留，不以这些依赖出口无限阻WK05独立切片。此仅B审查建议，未改共享账本。


## TXT-N02真实confirmation child独立核证

父唯一lane full运行N02，B仅只读原归档，不请求API/端口/进程、不改源码。24项绑定/清理检查全通过，证据b/product-txt-n02-independent-review.json绑定summary/live/browser-cleanup/UI日志SHA。原Action completed、payload摘要、Turn/action/request/session/目标、witness父与source/candidate摘要一致；保存revision1四字段等于人工确认候选。真实confirmation child仅一次POST200 completed，新child≠原parent，输入digest与持久packet/request_digest/result一致，tenant/user/session/turn/parent/action/payload/candidate/target唯一绑定；saved_revision1、same_run_resume=false、无执行/授权旗标、model_evidence空。

据WK06原验收，建议当前v9revision2+named、本地合成显式parent/action新Run结果消费accepted-bounded：真实人工保存后受管child权威读回已过，不称同Run恢复/通用模型准入。归档是已验证Runtime桥消费的API/持久回执，B独立核结构与digest；不声称无秘密情况下再次独验归档HMAC。目标同对象isolated local_real Run completed且本人ack已记录。

全案仍DRIVER_FAILED/whole_case_accepted=false：新固化/数据集/冻结/本人评测主体与0%candidate后，goBack找语义面板30秒超时，新回归未派发，质量报告/灰度/完整发布链未通过。不能把WK06切片或owner_cleanup作为整案通过。三port关闭、Chromium正常close回执、fixture/owner私有删除报告齐，profile独立检查false保持。父统一决定后续新判据，不重投已消费N02。


## 有界失败现场保留准备

父批准最小hold-only，修改前保留N02 owner原源于b/product-owner-n02-original-source.py。新增--failure-hold-seconds取0—600默认0；仅driver正常失败退出、同case live.plan_save_debug_pass=true、fixture仍存活且ready原bytes SHA与该receipt fixtureSHA相同时保活。固定monotonic截止受原fixture lease更早限制，不续期、不接命令、不自动spawn continuation。control.json仅非秘密ready私有路径、receipt路径/SHA、fixtureSHA及明确UTC截止；正常driver成功立即清理，到期/中断走原finally清理。父若需同原对象人工产品续接须窗口内另显式操作，owner不代办；原已删N01/N02 DB不恢复。

N03显式case白名单/精确marker已增，未读新输入oracle。ruff/AST及纯fake-clock13边界通过（0/600、非法-1/601、未pass/成功/已退/错fixture不保活、固定600秒虚拟截止、无命令、receipt绑定），证据product-owner-failure-hold-static.json。该验证不启动fixture/Chrome/模型，实际保活与清理仍待父有界运行验证；已交C源码独审。


## TXT-N03终态与保留门槛

父唯一full运行N03，B最终只读22项绑定/清理检查通过，证据product-txt-n03-independent-review.json。真实保存及一次confirmation child completed的Action/候选/父/source/session/target/输入摘要/持久回执唯一绑定一致，延续WK06有界受管读回证据；不替代目标答案验收。原target Run虽completed，原答案精确匹配失败，ui.log记录“独立后段验收”不等“校验完成”，全案DRIVER_FAILED，不能trim/repair/retry或改oracle。

plan_save_debug_pass未置true，因此严格不进入hold，control不存在；这不是保留机制失效，不为保活放宽答案门槛。三port关闭/Chromium正常close回执/fixture与owner私有删除报告齐，profile独立检查仍false。新hold仅静态验证，本次未实际保活。B未另请求API/端口/模型或启动进程，原N01/N02partial不覆盖。


## N03本地模型/输入路径只读审查

源码链未发现丢system_prompt或mock回声接线：Console source固定保存版本四字段摘要；Runtime draft_debug local_real通过draft_execution.agent_from_attempt恢复原snapshot.system_prompt/config，原current.input_text写RunInput单user消息并runner.drive。runner在local_generation.enabled时选择_local_generation_turn而非MockHarness.run_turn；prompt_parts明确system角色原人设+交替history+assistant前缀，完整超限拒绝不截断。_generate校manifest、不可变快照、离线tokenizer与llama进程、固定temp0/seed42/CPU，无推理缓存。mock是平台生命周期名，不据此判回声。

但N03原证据不足独立证明实际fresh模型请求：归档debug事件仅debug.started/text.delta/model.usage/debug.completed，结果local_real/Runcompleted、usage45输入5输出/model名；没有target_run_events/model.request的local_generation.model_digest/prompt_sha/fresh_inference。driver先做答案断言才GET原Run事件，失败导致关键证据未采。usage与status支持执行声明，不能单独证明真实新推理，更不能以实际答案恰好等于输入判定mock；也无法从已脱敏debug回执独立重建实际原输入prompt。不对N03补发模型或改答案。

建议仅在后续新独立case把同原Run model.request/response只读证据采集前置到答案断言前，保留真正FAIL，不降低fresh/答案判据。本轮只读，无模型/API/进程调用、无共享改动；源码SHA及缺失字段记录n03-local-generation-readonly-review.json。周五风险维持HIGH。


## 本地生成CLI prompt接口纯边界验证

独占新增services/runtime/tests/test_local_generation_cli_prompt_b.py，仅4项高价值接口边界：fake verify/snapshot/inference slot/_run，不调用真实tokenizer或模型，不跑standalone整文件。真实prompt_parts生成完整ChatML，fake _run在CLI -f调用时实际读取临时原文件UTF8 bytes，核system/user空白/换行/反斜杠/引号不变、tokenizer与generator读同原文件、manifest快照固定、offline/no-conversation/no-display-prompt/no-escape、最小进程环境及结束后临时文件删除。结果token计数必须来自fake CLI stderr47/6，缺输入/输出证据及256token耗尽均拒绝完成。

首次4PASS、ruff/UTF8/NUL/AST通过，证据local-cli-prompt-first.log/source.json。只证明该接口源码在受控替身下传递完整输入，不证明N03原请求fresh或实际本地模型能力，N03答案FAIL不改。
