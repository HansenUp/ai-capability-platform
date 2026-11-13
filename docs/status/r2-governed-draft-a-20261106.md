# R2受控草稿：A实际缺口与最小契约

核对基线：AGENTS.md、PROJECT_STATUS.md、project-state.json、implementation-plan第14/22节、acceptance-matrix及V1.2原型。上一批1436文件验收是历史通过，本批尚未验收；Console39仍16有界/23部分。目标仍为配置→真实草稿→明确固化→实际回归→质量发布→运行治理，未偏离主线。

## 实际链路及阻断

|操作|现有权威实现|本批阻断/出口|
|---|---|---|
|未发布真实草稿|draft_execution使用DebugAttempt冻结快照、detached AgentVersion、原生RunInput/Run/EventLog；单次CAS，未知不重投|validate_local仅model_free harness/显式RAG；拒绝user_input及写工具|
|独立本地生成|RAG内有固定GGUF/CPU生成；runner已有真实Usage/预算/Schema与模型事件|不能脱离RAG选择本地生成；新配置须明确固定模型，不造检索来源|
|等待输入/续跑|正式messages.input/resume、loop.user_input、事件重放和run_or_tail租约已有|resume对isolated-draft一律409，随后只会_load_agent正式版本；必须精确私有快照解引用|
|审批写工具|正式approve/reject、broker、operation幂等/结果未知对账已有|草稿白名单拒写工具；不得全局关闭审批或将合成写视作无效果|
|取消/超时|Run cancel CAS、active中断、budget累计已有|需要真实草稿页面入口与权威状态同步；HTTP超时不得自动产生第二Run|
|固化/发布|已有RAG、只读工具、TXT明确scope及严格报告|新独立生成/交互/写来源不能自动冒用旧scope资格；未知与不支持保留阻断|

## 最小契约与文件分工

1. B独立模型新增专属配置/执行模块及定向测试，复用现有GGUF锁定文件、CPU引擎与实际token计量。不要更改RAG来源语义或宽放model_versions。runner中单一显式分支、请求事件真实模型身份，由父集成。配置与RAG并存、未知字段、权重缺失、撤权、失败均应明确拒绝。
2. C新增私有交互授权/恢复辅助模块与测试；消息API、draft_execution、runner由父统一接线。所有恢复固定原RunInput、原快照、原run_id，使用现有lease与事件重放；不能新建版本/新Run。只有明确等待输入/审批后的working状态可续；终态、重复输入、不同主体、篡改marker和同名正式版本都不能转移执行。
3. input/approve/reject在写状态前同样重验当前私有快照/Agent ACL；仅同租户或Run主体不足以证明撤权后仍获授权。审批人可决策但不得冒充发起人续跑。cancel沿既有授权，不能使撤权者读私有内容。
4. D受控写工具使用单独明确合成白名单与现有ToolSpec/gate/broker。保留需要审批、执行前身份重验、相同operation幂等键及unknown对账。声明external_effect时必须区分本地合成效果与真实业务效果，不能沿用所有真实草稿无效果的笼统结论。
5. E质量应分别定义独立生成/交互/写工具的支持边界。交互须冻结完整已授权输入/回答与事件绑定；实际回归不应静默重放审批决定或再次写业务，未具备安全可重放fixture时明确不支持。生成输出不可假定逐字稳定，更不能拿旧RAG引用规则解释无检索答案。
6. F产品复用原调试/Run/审批界面，呈现waiting、输入提交、批准/拒绝、恢复、取消及unknown出口。DebugAttempt首次驱动结束可能仅input-required，debug.completed不代表业务completed；后续receipt的run_state/text应从权威事件刷新，ACK不能丢失运行绑定。

## 统一验收最小集

- 独立模型：从Builder保存明确模型配置，未发布草稿真实生成，显示固定模型/真实Usage，固化/实际回归/报告/发布按明确新scope验证。缺权重或错误锁不回退Mock。
- 交互：真实草稿请求输入→页面提交→原Run恢复完成；重复提交/恢复不会产生第二输入或第二Run；取消与超时出口可见。
- 写工具：审批前零执行；批准后原Run只执行一次；拒绝/撤权后零执行；断点unknown保持证据且不盲重试。只能本地合成工具。
- 安全独审：不同主体/租户、同名正式快照、篡改rollout、撤权后input/approve/resume/read、重复恢复/执行、过期身份，以及旧只读/TXT/RAG回归。
- 最终从固定候选运行真实页面链路，mock页面契约单列，不能把API脚本代办业务计作产品闭环。

本报告只读核对业务代码，无业务实现改动、无新模型下载、无测试通过声明、无提交推送。
