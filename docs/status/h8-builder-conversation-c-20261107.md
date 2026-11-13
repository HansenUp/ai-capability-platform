# 8小时主线 C：对话产品组件与验收

日期：2026-11-07。当前已交付组件/解析合同并通过HTTP安全验证；真实0.5B语义链失败已保留，不能由HTTP合同替代。

## 实现

新增BuilderConversation.vue，由父挂入现有BuilderAssistant的当前持久会话。输入当前operator/sessionId/expectedRevision/blocked，输出proposal-created（父只读刷新服务端提案卡）、authorization-lost及busy-change。模型没有确认或保存工具；该组件的propose结果只引导用户核对既有差异卡。

组件调用GET/POST /builder/sessions/{sid}/conversation及显式turn cancel。token每次发送即从输入清空，仅本次X-AI-User-Token请求头，不写对话/localStorage。当前签名身份由服务端复核，前端在异步投影前重新检查本标签savedOperator和props身份；tenant/user/session不符的历史失败关闭。自然语言输入上限2000，与Runtime和Console合同一致。

planning/unknown或本地请求丢响应锁新规划，仅允许GET对账或停止已登记规划；无自动重投。停止只承诺阻止本轮产生新提案，不声称推理物理停止。complete=false的截断历史不能当没有在途规划，保持发送锁。refresh可恢复持久turn，模型unavailable真实展示失败和既有表单出口。

Vue请求计时器捕获本轮AbortController，旧请求超时不得中止新身份/新会话请求。未发送输入/未知规划的路由离开提示保留用户意图；所有模型内容仅文本插值，不执行其中指令。

## 验证与证据范围

`node --test tests/builder-conversation.test.mjs`：6项通过，覆盖scope/请求/revision绑定、模型声称成功不替代server action、失败回执不授提案资格、活动/取消状态、重复/坏时间/空澄清与不完整历史。直接已安装vue-tsc --noEmit及两browser脚本node --check通过。没有联网安装依赖。

h8-builder-conversation-http.test.mjs：5个已通过HTTP合同，分别澄清与临时令牌、丢响应planning及显式取消、错tenant不投影、同标签身份切换迟到结果拒绝、unavailable不伪造提案/不自动重试。这些使用HTTP替身，不证明模型质量。

h8-builder-conversation-live.test.mjs：2个已运行但当前0.5B失败的真实本地模型UI场景。需求不足必须真实澄清且不写Agent；明确需求必须通过真实模型提案、server diff、人类确认保存、刷新与表单打开同草稿。没有业务API代办或mock模型输出；GET /agents只用于验证。若模型未达到预期，保留实际失败并记录阻断，不放宽或改成HTTP成功。

父负责fixture启动、共享接线和最终候选；本报告不借旧R2通过为自然语言链背书。未提交推送，不扩真实业务/付费/生产。

## 实测结果与当前边界

首轮c-conversation-first.log为7项：HTTP5通过、真实模型2失败。之后只读当前session持久turn，两个均completed/refuse；evidence显示原锁定0.5B、native-schema sampling、fresh_inference=true、postprocessing_repair=false，因此是实际模型误拒绝，不是未执行或页面投影错误。归档c-conversation-05b-readback.json。保持原澄清/精确草稿断言不降；脚本后来仅新增终态早失败与截图/文本诊断，避免已知拒绝后无意义等100秒，不重跑0.5B。

最终C第二批c-debug-first.log中，同一最终组件的HTTP5再次通过（包含持久planning/unknown向父持续发busy锁，防迟到提案覆盖本地手工编辑）。真实模型待独立新policy准入后再验证，不标自然语言主线已完成。
