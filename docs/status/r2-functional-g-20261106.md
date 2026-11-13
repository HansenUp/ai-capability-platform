# R2功能收口G：冻结用例兼容性产品交互

已接入C的只读兼容性服务，复用既有回归与发布状态机，无新增模型算法。

冻结数据集回归区新增“检查当前版本用例兼容性”。显示可复用仍需回归、需要重新固化、暂不可用三种状态及逐用例原因。模型、提示、来源或政策不兼容时，本页阻止启动回归，并提供同Agent/版本的正式候选准备入口；正式执行完成后通过既有固化入口创建新冻结集，不改写原冻结集或reference。

检查显式可选，以保持旧回归客户端协议兼容。未检查并不代表兼容，旧服务端权威回归/发布检查继续有效；一旦查到不兼容或不可用，本页不能据此启动回归。ready只表示冻结来源适用于当前候选，不是评分通过或发布资格，接口不执行生成评分。

新增严格响应parser：schema、有限计数、逐case与汇总、状态/下一步一致性、唯一case、政策摘要和各范围指纹均核验。结果绑定当前Agent/版本/config/snapshot/冻结集摘要，身份、字段、数据集选择或重读清空旧检查；请求期间选择变化通过epoch和范围检查丢弃晚到响应。401/403/404遵循已有清数据规则，不展示后台异常正文。

唯一业务文件：
- apps/console-web/src/components/QualityWorkbench.vue
- apps/console-web/src/quality-chain.ts

新增测试：quality-compatibility.test.mjs、browser/r2-functional-quality-reuse.test.mjs。

验证：5新单元+8既有quality-chain单元共13通过；4新HTTPmock页面契约+4既有主线质量页面契约共8通过；vue-tsc通过。证据位于docs/evidence/r2-functional-20261106/g-quality-{unit,browser,types}.log。首次类型检查发现新按钮属性缺闭引号，修复后重跑通过；没有改变业务阈值。

页面契约明确使用HTTP mock，不替代父agent最终真实UI/后端组合验收。未启动私有服务，复用父拥有的本地fixture；自有浏览器已关闭。未提交推送，未改共享API/SDK或全局清单。
