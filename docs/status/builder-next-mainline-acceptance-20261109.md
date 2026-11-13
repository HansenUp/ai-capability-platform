# Builder后续主线：本批有界集成验收

日期：2026-11-09。结论：**工程增量及P1真实原生取消恢复有界通过；通用自由自然语言规划仍NO_GO，整体主线未完成。** 仅本地合成，不属于生产准出或全部22项Builder能力完成。

## 已落地与验证范围

| 增量 | 实际结果与边界 |
|---|---|
| 原Run安全阶段诊断 | 接入真实Runner/Harness；NL01新请求真实超时已保全阶段与固定分类。旧C01原因仍UNKNOWN，不补写历史原因。默认关闭、私有目录、无原文/令牌/伪造输出摘要。 |
| 原回归请求恢复 | Console在派发前持久化原请求引用，按当前身份/会话/版本/配置重验；跨标签从服务端读取，未知不重投。迁移0016及HTTP挂载场景通过；尚无新的自由NL完整质量链证明。 |
| 显式规划资源与版本 | V21/受管V13，Guide10/projection13，固定现有14B资源。CPU4、context4096、output512、8原生调用/Runwall1800不变；setup60/native300/step360按剩余wall收紧。实际版本/目录/资源/输入摘要从Run贯通Console校验。 |
| 模型拒绝原因 | 仅V13拒绝结果投影原生固定码，明确来源是模型判断、不是服务端越权认定。真实GET-only桌面/390窄屏DOM与补图通过，旧版回退文案保持。 |
| 已取消原请求的停止恢复 | 当前人类身份核对同一原Run，fresh GET后重新输入令牌并明确确认；未知只读恢复，不生成新Run/提案/保存。原START取消回包不再自动切会话卸载恢复组件，显式打开会话保持。 |

## 新独立CANCEL03真实验收

冻结原输入/oracle后，独审14项再执行一次原START。原Run `run_0f55c8b2434a46f18b5269a39ece9ce8`，父UI作业33466、owner见证作业36249均exit0。

- 同一Run登记中只读等待，工作态后由owner独立见证实际CLI PID15944与唯一工作Run；arm时见证age1.038秒。
- 私有故障通道默认关闭、本次显式开启；真实HMAC账本仅一条精确原URL与五键取消packet匹配的 `delivered:false`。没有伪造Runtime回复、业务DB写或再次arm。
- 页面只发送1次START、1次初次取消、1次重新核权/人工确认的恢复停止；末次显式GET核对同一Run为canceled、不可再停止。
- 原Run canceled、Turn cancelled。B与C在清理前分别核对原CLI已退出、owner仍活；两次晚到读取无pending/动作/目标保存，受管Run总数仍1。
- 1 request/0 response；中断调用用量为 **UNKNOWN**，不是0。进程归属是受控单lane见证，不冒称操作系统级严格Run↔PID绑定；不是规划或质量链准入。

[实际UI](../evidence/builder-next-mainline-20261109/parent-cancel03-original-ui/live.json)、[独立最终验收](../evidence/builder-next-mainline-20261109/c-cancel03-bounded-final-audit.json)、[来源终审](../evidence/builder-next-mainline-20261109/final-source-provenance-audit-a.json)。

## 固定候选与检查复用

候选6实际执行383项Python、37项Node、双冷迁移Runtime0022/Console0016、SDK/Console/Portal类型构建通过。随后只有owner helper及其测试改动，并新增独立CANCEL03驱动；所有其他候选6源码逐字节相同，481项产品核心源未变。

最终候选7实归档2016文件、冻结489源；本次新增执行35项定向Python、双冷迁移及新驱动语法检查，172项候选模块0逃逸、0原生模型尝试、0源码漂移，临时抽取已清理。候选6的383/37及类型构建结果仅按同源证明继承，**没有计作候选7重新执行**。

[候选7复现](../evidence/builder-next-mainline-20261109/fixed-candidate7/candidate-reproduction.json)、[独立候选审计](../evidence/builder-next-mainline-20261109/fixed-candidate7-readonly-audit-a.json)。生命周期另有一次真实浏览器HTTP mock异步竞态检查通过，明确不是原生取消证明。

## 未通过事实与下一优先级

D02冗余澄清、NL01真实超时、NL02错误敏感操作拒绝、NL03错误跨租户拒绝全部保留。NL03只增加真实归属事实的一次已消费案例诊断仍拒绝，未计新验证；未发现合法工具分支不可达、目录误标或CLI重复ChatML包装的确定代码错误，内部误拒原因仍未知。**当前14B通用规划仍NO_GO，不启动新提案保存/目标执行/质量发布来绕过它。**

CANCEL02原首次读取时处于合法submitted登记中间态，驱动提前断言working失败；无ready、arm或取消分支，是FAIL_PRECONDITION/NOT_EXERCISED，不被新CANCEL03覆盖。其原请求后续只为清理取消，中断用量UNKNOWN。旧C11重复回答及unknown/0%、C07未完成读取、C01原因UNKNOWN均保持。没有重跑旧案例凑通过、修补模型输出、提高质量断言上限或降低门槛。

下一步首先锁定具备真实规划能力的模型/协议候选并用全新独立正常/必要澄清/越权判据准入，再完成正确原提案→人类保存→真实目标Run→新固化回归→合格报告人工10%到0%。NL工具/撤权覆盖继续保留，单项签名Skill待核心出口通过，完整R3–R9不扩。

## 清理与交付边界

所有本批fixture1–8均已有归属清理记录；最终fixture8的owner与2子进程退出、3端口关闭，metadata、临时令牌、诊断与HMAC secret/commands均已删除。真实取消产生的一条`native_run/inference_cancelled`安全分类保留，无原生输出原文。物理停止是在清理前核验，未以清理杀进程替代验收。

[最终清理](../evidence/builder-post-round2-20261109/fixture8-b-owned/cleanup-result.json)。原型181摘要未变。未提交/推送，未接真实业务、付费模型或生产。旧ai-8-agent保持暂停，没有新自动窗口或聊天归档。完整状态见[本批机器状态](builder-next-mainline-20261109.json)。
