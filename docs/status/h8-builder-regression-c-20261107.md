# 8小时主线 C4：同会话实际数据集/回归/报告/发布交接

2026-11-07。C独占新增BuilderQualityRegression.vue、builder-regression.ts及专项测试，嵌在当前已真实固化的Capture组件下；父所有共享页面/main/db/迁移不由C修改。后端使用B的session-target桥，既有Runtime质量状态机、回执和发布闸门保持。

## 实际功能

在当前签名用户授权下先读取quality/state，从实际重读的dataset/regression回执恢复，明确bookmark_is_receipt=false。若最近回归绑定其他同Agent冻结集，会经原dataset API读取该冻结集并核对owner/Agent/版本/digest/revision，不将错误书签配对当有效质量证据。

可用当前实际capture_request_id创建新数据集（服务端解析capture IDs），明确冻结，读取实际compatibility并从其config_digest绑定新的回归。模型没有consent或批准工具。当前候选不存在时不自动预发布或给假hash；提供原发布页受控候选前置，原Runtime兼容性仍须真正通过。新回归必须明确授权，状态/子任务记录/报告来自实际服务；UNKNOWN/CANCEL_REQUESTED保持新写锁，取消不假称已停止所有副作用。

创建/冻结/启动/取消网络结果未知时固定原request UUID或regression ID，只GET原回执，绝不自动生成新ID重投。本标签只保存动作类型、UUID、实际摘要及case ID，不保存token或输入输出；恢复仍须服务端实际当前权限与所有者检查，客户端记录不代表成功。成功后的server导航书签恢复实际数据集/回归，不重复执行。活动回归或未知请求持续锁父的新草稿操作与会话切换；身份切换清正文与令牌。

质量报告重用原严格parser与assertQualityReportScope，并重验tenant/owner、实际regression、当前Agent/version、完整冻结集revision/digest、候选config digest。仅实际publish_eligible并有匹配quality引用时提供原发布确认页；报告显示0..1的实际通过率换算为百分数，不用模型文本生成通过结论。有限合成/参考一致性不称通用正确率。

## 验证

四个新helper单元共21通过：conversation6/debug4/capture5/regression6。直接已安装vue-tsc --noEmit通过，无新依赖安装。新regression6重点验证owner/Agent/原capture、旧版本兼容性、回归tenant/owner/dataset/config、伪造unknown通过报告、书签与实际ID不符、未知恢复不能接受任意path/token/缺scope。

C最终定向组合c-mainline-combined.log：15/15通过＝HTTP合同14（conversation5、debug3、capture3、regression3）＋真实全链1。HTTPregression3覆盖：启动丢响应刷新只GET原request、错config_digest的publish_eligible报告不能给发布入口、未知取消读到CANCEL_REQUESTED仍不授报告/新回归。HTTP替身不当实际模型或回归证据。

真实全链原样两次通过：c-regression-first.log 1/1约8.65秒，最终组合中约7.88秒。全由页面业务操作，无API代办写入/无mock服务端结果：

1. 当前会话实际保存公开合成Mock-harness草稿；真实隔离runner登记UUID、reload精确恢复、execute一次、读取实际事件、ACK一次。
2. ACK后reload经server previous_attempt恢复同实际Run；本会话脱敏预览、明确consent、capture一次；再次reload经quality/state恢复相同capture，POST仍一次。
3. 本会话实际创建包含该用例的新dataset并freeze；经已有发布页由用户明确确认0%白名单candidate，未假称已通过质量。
4. 返回原session，经当前权限恢复实际Run/capture/frozen dataset，真实compat ready；明确启动新regression，读取实际COMPLETED及其新报告100%。
5. 只有该actual quality引用进入原发布页；显式只读重算passed，用户确认100%灰度放量。最终候选/质量/权限闸门仍由原后端执行，不是仅跳转页面。

测试h8-builder-regression-live.test.mjs的业务动作均UI；原debug/capture脚本只读GET /agents验证或现质量中心读取也不代办业务。该真实全链的目标执行是Mock-harness平台runner，非LLM推理，文案和证据保持区分。1440/390截图h8-regression-report-real-*及published-real-390等在shots，窄屏全局无横向溢出。

其他已通过事实保留：c-debug-first.log 9/9（早期HTTP8+真实debug1），c-quality-first.log 12/12（HTTP11+真实capture/书签1），范围逐步重叠不能相加。当前0.5B自然语言两例真实completed/refuse失败在c-conversation-first.log及只读readback保留；本质量链不替代模型准入，也不宣称自然语言Builder整体完成。7B需A唯一新policy验证后原样重测。

父负责最终固定候选/冷迁移/构建和自有夹具清理；本子报告不把局部21/15定向通过当全局最终验收。未提交推送，不真实业务/付费/生产/正式通知。
