# 8小时主线 B：受管对话服务首批

新增 builder_conversation.py：当前签名human与Console身份绑定；会话目标/归属校验；持久turn、请求摘要防重、session revision CAS与planning/unknown锁；四轮最小history；冻结baseline与平台受管descriptor；调用Runtime /v1/builder/plan，不提供模型确认或写工具。

模型提案通过共享sessions.create_proposal生成待人类确认动作。最终turn完成和proposal同事务，迟到结果受turn.state CAS限制。显式取消planning/unknown不声称物理停止推理；旧请求只能读持久结果，不自动重派。Runtime规划前后都重验签名身份。模型不可用或坏响应失败关闭，无草稿写入。

定向3项真实Console HTTP测试通过，1条既有Starlettewarning；planner响应使用MockTransport，仅为合同/原子提案测试，不是模型胜任或自然语言产品验收。覆盖模型不可用回执防重、USER拒绝、实际待确认proposal持久化且不写Agent。原始shell追加测试曾生成非UTF8/NUL尾部，已清除恢复原有测试，再用apply_patch追加并原样通过；源码最终需父统一UTF8/NUL扫描。

待父集成真实Runtime模型与产品、补并发/取消/失败事务独立攻击、真实UI及固定候选。接口GET /builder/sessions/{sid}/conversation返回builder-conversation-v1、session_id/tenant_id/user_id/turns/complete；POST同路径输入request_id/message/expected_revision及本次human令牌。取消POST .../conversation/{tid}/cancel。

目前规划失败/过长上下文拒绝是明确限制，不承诺通用自主Agent。B2调试到发布尚未在本模块实现。
