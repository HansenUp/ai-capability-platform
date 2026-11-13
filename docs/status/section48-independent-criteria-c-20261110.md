# 第48批独立判据冻结（C）

仅收口WK04工具三态/当前授权、WK12代表性异常、WK13双入口390操作。风险HIGH。父单模型/服务lane；C仅native0软件与原证据只读，不改生产，不重投旧失败。

工具inherit/selected允许真实保存展示与显式unsupported出口，不要求完整selected工具质量链。授权≠兼容，unsupported不得隐式变none。

## S48-C-01 · WK04 · 三态真实保存与同revision显示

依赖：B mode合同；root共享接线

判据：
- none=tools[]；inherit=tools键缺失；selected=精确去重名称列表，三者不得互转或补默认
- 真实SQLite原session/action人工确认保存后GET四字段/revision严格等原值，保留扩展null/false/数组
- 实际390控件核三态说明与原配置；同对象同revision表单/对话卡一致

证据：真实SQLite+HTTP；受控actualSFC390

复用边界：既有none实际Q01/MT02可复用正链，不替代inherit/selected持久化

## S48-C-02 · WK04/WK12 · 新鲜权限撤销与Schema漂移拒绝

依赖：S48-C-01；root当前catalog/Schema接口

判据：
- 先合法目录/原Schema，再在保存确认或执行准入前撤权；实际服务端403且无成功action/Run/覆盖保存
- 同名工具Schema digest改变，服务端明确409或合同定义stale拒绝；不能只测试纯helper参数
- 拒绝后GET原对象保留四项/revision；无隐式改none、无重投、无假执行

证据：真实SQLite+HTTP权限拒绝；实际服务端fresh读取+mutable授权目录fixture

复用边界：旧preflight纯helper不计新服务端fresh证明

## S48-C-03 · WK04 · 未支持模式显式产品出口

依赖：S48-C-01；S48-C-02

判据：
- 对本地独立文本profile，inherit/selected若不支持须产品明确unsupported且execution_verified/authorizes false
- 用户能显式改回none并重新确认保存后继续既有流程；原不支持请求不得创建target Run
- 不要求selected完整工具/评测/审批生命周期；支持与授权是两独立判断

证据：实际SFC390操作；服务端准入拒绝

复用边界：既有none目标Run/质量链复用，不因此再发模型

## S48-C-04 · WK12 · 文本CAS与丢回复unknown/取消

依赖：root受影响源码冻结

判据：
- 实际DB：外部revision变化后原确认CAS409，原新revision不被覆盖
- 规划或确认丢回复后原request/action GET核对；仅一次派发；unknown不能采用成功/新baseline
- 逻辑取消200保留creates_run/admission unknown与physical_stop false；旧cancelled action确认拒绝且无新Run

证据：真实SQLite+HTTP；受控actualSFC390

复用边界：section47 test_builder_exceptions47_independent_c.py四项可原源码复用/受影响源重验；不重投N01-03/MT01

## S48-C-05 · WK12 · RAG质量failed/unknown与发布拒绝

依赖：A质量390窄列/焦点；root当前发布权限

判据：
- 以公开fakeNN typed evidence受控HTTP呈现failed与unknown，完整来源/审计分歧可读，原report/current scope不变
- actualSFC人工点击质量或发布检查后显示拒绝；不得发布/自动重跑/降低NLI阈值/把hint当授权
- 资源token缺失401与当前主体拒绝出口保留，令牌/旧scope clear；服务端拒绝至少一条真实DB/API证据

证据：实际SFC390操作；真实SQLite+HTTP拒绝

复用边界：RAG08真实target/newchild/report/10to0正链及D04模型准入原证据复用；无新增RAG场景/推理

## S48-C-06 · WK12 · 最小受管循环原Action与当前scope反例

依赖：root共享授权/当前目录变更影响审查

判据：
- 原parent terminal后只可显式parent/action绑定新child，不称同Run恢复
- 原Action跨tenant/user/role/revision或payload摘要被替换时拒绝；已cancelled/已消费action不得再次派发
- 真实Run/ToolBroker持久化或真实SQLite original binding证据；签名helper阳性不冒Runtime权限

证据：真实DB/runner/Broker native0工程；服务端拒绝

复用边界：既有C real-runner/签名bridge反例按源SHA可复用；本批触及fresh预检的路径必须重验

## S48-C-07 · WK13/WK07 · 390双入口等价与完整证据可操作

依赖：A局部390修复；S48-C-01；S48-C-03

判据：
- 390从表单输入/高级JSON→显式提案/人工确认保存→同revision对话/卡片与表单读回严格四项一致
- 390从语义pending展开完整配置→单独取消旧提案→明确新intent/人工保存；旧action不可能误确认
- 实际键盘Tab/Space/Enter与可见焦点；展开typed完整claim/sourceledger/rawaudit/参考双向候选，在有限宽度可读且无横向溢出
- 不能仅终态截图；记录按钮/字段动作、同scope raw回执/revision、截屏前后、overflow与焦点。受控响应明确不冒自由NL模型准入

证据：actualSFC scopedCSS+Router HTTP390工程；原保存回执绑定

复用边界：旧1440真实NL/RAG08正链、390截图复用为历史；当前改后完整操作必须新验

## S48-C-08 · WK13/WK12 · 390未知/撤权焦点与不越闸

依赖：S48-C-04；S48-C-05；A焦点修复

判据：
- unknown恢复只GET原request，不得第二POST；错误/取消后焦点到当前可操作出口而不跳旧disabled控件
- 身份/目标切换清令牌/旧证据；迟到旧scope回包不能解锁当前会话或填旧report
- 401/403后原对象/已知回执保留适当范围，显示重新授权/只读核对出口；无权限写网络0

证据：actualSFC390 HTTP阴性；原服务端拒绝复用

复用边界：旧critical390局部工程与section47资源token scope6测试可复用；新被改SFC需操作重验

## 准出

8个必要切片分别留sourceSHA/原回执/持久化状态/操作记录。真实SQLite权限拒绝与实际390控件操作为强制项；软件、受控Chrome与既有真实模型业务证据分别计，不以数量或截图代替整链。未满足行保持partial，不影响既有RAG08/RB01有限准出；本周整体仍partial/HIGH。
