# B2 会话目标隔离调试适配首批

新增console_api/builder_debug.py，仅为既有draft_debug_proxy的会话目标适配，没有另建Runner、审批、幂等账本或结果状态机。父已接router。

prefix /builder/sessions/{sid}/debug：GET /source取得当前真实草稿快照与摘要；POST /attempts只接受预先冻结UUID、text、expected_digest、mock_override与execution_mode，从owned_session导出目标；GET /attempts/{uuid}及/events；POST /execute、/acknowledge、/reconcile沿原Evidence字段。取消已准备attempt沿原acknowledge.cancel_prepared，不新增含糊取消动作。

所有HTTP入口requireADMIN，先核当前tenant/user会话和目标归属；读取/执行/回执操作再经原proxy.inspect，用source_agent/source_version匹配会话目标，失败不派发。原proxy继续签名human绑定、草稿摘要重验与未知执行保护。mock_only/local_real均显式传递，不能默改；同target的两个owned会话可能读取同一signedhuman attempt，不声称attempt归某一个会话唯一所有。

5项HTTP适配合同测试通过，1条旧Starlette弃用warning：目标服务端导出、拒绝客户端覆盖、local_real不降级、三类跨目标动作阻断、会话跨用户/撤权在attempt查询前拒绝。测试中原proxy函数被定向替代，只证明适配合同，不证明实际Runner或产品闭环；真实prepare→execute→events→ack及未知恢复仍由父在实际隔离夹具统一验收。

源码/测试由B独占，未修改旧proxy/main/db或conversation模块；尚未接会话质量固化/回归/发布。

补充刷新恢复：GET /debug/attempts读取原active账本，匹配当前target返回active；其他target或other_workbench_active返回busy_other_target=true且不泄露其attempt，不冒认空闲。补独立跨目标active投影测试后最终6项通过/1warning。
