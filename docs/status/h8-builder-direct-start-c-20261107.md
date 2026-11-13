# 8小时主线 C5：自然语言直接开始入口

2026-11-07。新增BuilderConversationStart.vue、builder-conversation-start.ts与专项测试；父在无当前session区域挂入，父拥有页面/路由/main/db接线。C未改旧四增量的业务逻辑。

## 实际交互与合同

用户只填用途需求和本次签名用户token，无需先填Agent ID。POST /builder/conversation-starts仅含新request UUID与<=2000字message。目标命名由服务端tenant/user/request namespace派生，不采模型target/Owner声明：sid为SHA64，agent_id='agent-'+sid前32字符、version1；客户端重验scope、nonce、session正文和派生target一致。初始turn绑定start-UUID/new revision0及原消息；模型failed也可回真实session供后续手工/对话恢复，但不宣称Agent已保存。

组件只emit session-ready交父只读read(sid)；模型propose仍走既有server差异卡和人类confirm，不在启动组件保存Agent。unknown/planning且turn=null时不emit，也禁手动打开session，以免初始creator尚未落turn时用户另发规划。只读GET仍用原UUID；404不当无效果，不换UUID自动重投。

显式POST /starts/{UUID}/cancel使用新token，复用同初始nonce的服务端取消/tombstone。取消超时仍GET原UUID；只有failed/cancelled实际回执，或实际已有turn的当前会话，才交父进入。文案明确逻辑停止不承诺推理物理终止。父/B还在server normal-plan入口阻止startup未决时非initial请求，UI不是唯一保护。

每次token发送立即清空，只入当前header。sessionStorage仅按tenant/user key保存request_id，不存message、token、输出或成功状态；身份/租户/角色改变清所有正文，迟到响应投影前再次核对savedOperator。存储不可用明确警告，当前锁保留。known-only readonly handoff允许进入已验证的当前sid，不被未知导航提示误挡；其他离开仍提示未发送/待核对意图。

## 验证与待验边界

helper5项通过：actor/nonce绑定、目标namespace和session一致、初始turn原请求/新建基线/原消息绑定、failed/cancelled真实session与矛盾终态拒绝、最小恢复metadata剥离私有字段。

c-start-http-first.log为6/6通过：直接nonce/message单次POST、不保存Agent；丢响应刷新只GET同UUID；GET404保持unknown锁；同标签身份改变拒绝迟到结果；unknown无initialturn不开放session且旧手工新session也被busy锁；显式停止丢响应后仅GET，不重复规划/停止。HTTP替身不证明真实模型或服务端创建。源码类型检查通过。

h8-builder-start-live.test.mjs真实两例已准备但尚未运行，等待A唯一7B资格作业就绪后原样执行：不手输ID的实际提案→人类确认保存→reload同Agent，以及不足需求必须真实澄清且不保存。只读GET /agents用于验证，不代办业务写入。原0.5B两误拒绝失败仍保留，不能因HTTP6通过宣称自然语言直接建Agent已验。

此入口减少用户建Agent前置步骤，不新增管理员权限或真实业务/付费/生产接入；未提交推送。父负责服务端取消竞态、最终集成候选、真实模型/页面与资源清理。

最终补充：failed外层必须有真实failed/cancelled turn，不接受failed+null；409保留原nonce待核对。helper5原样通过。该小修后尝试集中HTTP时夹具metadata已清理（c-start-http-final.log ENOENT），测试尚未执行，不能记产品失败或最终新通过；待下一stable夹具复核。先前c-start-http-first.log的HTTP6通过事实保持。

新stable夹具补验：c-start-http-final.log已实际执行当前源码HTTP6/6通过（5.22秒）；取代上一段该路径当时ENOENT的待验状态，不覆盖早期失败事实。父另有7组HTTP组合28/28，集合重叠不累加。真实模型两例仍待A资格验证，无新推理。
