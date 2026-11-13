# A：交互及合成写质量重放缺口核对（2026-11-06）

本批按用户已授权R0–R2主线与八角色三槽推进，未偏离主线。上批已走通独立生成质量发布、私有交互及写工具执行治理；本批要把后两类来源接到显式固化冻结、真实新子Run回归、严格质量报告与发布。仅本地公开合成、无真实业务/付费/生产/提交推送。A只读业务代码，仅写本报告，无测试通过或业务实现声明。

## 实际阻断

|用户操作|实际现状|本批最小出口|
|---|---|---|
|草稿完成后固化|draft_execution的quality_capture_supported对draft_lifecycle/draft_tools固定false；capture显式拒这些配置与input/approval/tool事件|显式新质量政策、来源当前授权、完整事件和终态重验后才开放入口|
|交互来源冻结|原RunInput仅最初user输入；input.provided不含完整回答，实际回答在对应tool.result.output，可能外置；当前capture只取单输入/输出|冻结一个合法request_user_input的prompt/schema、原始规范answer、请求/提交/结果序列与来源摘要；拒外置、脱敏变更、未知和多轮未支持组合|
|写来源冻结|已有不同人员审批、参数摘要/有效期、broker operation与执行结果，但只读工具证据不接受write_high|固定ticket.close_batch/T-SYNTHETIC-*、真实源审批/决定/执行/结果顺序及摘要，旧批准仅来源，不是新授权|
|新回归执行|regression.bounded拒交互/写；api.quality_regressions.execute遇非completed直接STOPPED_PARTIAL|新子Run先实际执行到挂起；新待办状态可恢复观察，不能当失败终态或完成|
|子Run补输入/审批后恢复|普通messages.resume可加载正式同名版本，quality marker已有worker拒执行保护；无质量专属续跑声明|父quality_access精确parent/child/dataset/candidate/RunInput绑定，D专属continue使用同Run、原输入、当前owner、lease与单wake CAS；普通resume拒新受控质量Run|
|质量证据与发布|现evidence拒input/approval事件、固定单轮response；report/Console无新scope|新scope/allcase完整来源重验；当前身份/源权限/不可变快照/新审批/实际结果不可验证均阻断；管理summary剥明细，不信任前端passflag|

额外分级阻断：`ai_contract.ToolSpec.data_class`默认internal，现`user_input.TOOL`没有public声明；`user_input._answer`直接沿该描述符记tool.result.data_class。**不能把旧internal来源静默重标public**。应只为显式本地合成质量profile使用经固定schema核验的public合成描述符，并使runner注入与_answer采用相同权威描述；新建source重新执行后取证。旧internal来源给重跑出口。默认平台TOOL与生产分级保持。

## 依赖与安全契约

1. B独占交互证据模块：源Run必须completed、本人/租户、精确草稿快照与当前权限、唯一真实input请求；原answer/schema/result可核验并原样符合合成清理政策。回归重新触发请求，再走真实input规则提交冻结answer，不能直接复制tool.result或伪造input事件。
2. C独占写证据模块：源调用必须固定高风险规格、公开合成命名、真实审批与执行完成；比较稳定工具/spec/参数/结果证据，run/call/operation等执行身份必须各Run独立，不能要求跨Run复用幂等键。
3. D持有api/quality_regressions与quality_replay：预留新child→真实执行→等待输入/审批→显式继续→真实终态。每次挂起唤醒持久化一次派发声明，先持租约再CAS；lost reply只观察，不盲重投。未知写走既有对账出口，不能凭人工补记结果当自动质量通过。
4. 写子Run每次回归须另一当前人员**重新批准当前子Run的call_id/params_hash及期限**，执行前再经原gate/broker。严禁把源TOOL_APPROVED写入新事件流、把旧批准填入GateContext，或自动以owner身份批准自己。拒绝、过期、撤权、未批、未知均不产合格报告。
5. 父quality_access resolver统一普通读取、审批投影、messages/workbench输入及底层user_input快照加载；精确quality marker与反向child绑定都校验，缺失/篡改不得降级到同名正式版本。审批人只能当前授权的待办元信息，不能取得source/answer/模型全量内容；服务侧不伪造owner JWT或猜测旧组/角色。
6. E接capture/datasets/source contracts/regression/report/reuse；F接产品入口与质量待办；G独审权限撤销、旧批准复用、跨租户/源篡改、普通resume绕过、并发/未知重投；H只通过真实页面完成两条新主线，API或mock页面证据单列。
7. 审批期限应验证实际执行在批准有效期内；报告读取时不能仅因已完成调用的历史审批自然到期就推断执行违规，也不能忽略执行时已过期。源审批是可审计来源事实，新调用当前授权仍由新gate决定。

## 最小验收出口

- 交互：显式合成质量配置→未发布草稿真实请求/本人回答/完成→当前授权固化与冻结→新child真实请求并提交冻结answer→实际完成→新scope报告→Console权威重验与发布。原answer被篡改、外置/敏感/未知、当前撤权、请求schema不符均拒绝。
- 写：真实源异人批准完成→固化冻结→新child真实挂起，审批前0执行→另一当前人员在页面核对新参数并批准→owner显式继续→该新Run实际执行恰一次→报告/发布。第二次回归仍须新的批准；旧源批准或前一回归批准不授资格。
- 负向：未批/拒绝/过期/撤权0执行；已执行丢响应/并发继续不重复效果；未知不可获发布资格；篡改marker/child/dataset/candidate/source/RunInput无正式快照回退；旧15条真实UI和既有quality scopes兼容。

完整R2与181原型仍保留差异；新scope通过只证明当前有界交互及合成工具来源与参考输出可重放，不能声称真实业务效果、LLM自主工具规划或通用事实正确性。
