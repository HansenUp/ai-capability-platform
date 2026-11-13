# H 真实UI独立验收

最终新源码与新夹具真实UI **2/2通过，13.10秒**，证据 `docs/evidence/r2-governed-replay-20261106/h-ui-verified.log`。业务全经可见产品页面操作，无page.request/route/SQL代办；合成夹具仅初始化。

交互：Builder显式quality optin，未发布草稿真实等待输入，ACK后本人提交schema兼容蓝色答案并同Run恢复；显式预览/固化/冻结实际answer，0%正式候选，新子Run真实请求并重放answer，报告通过，Console重验并100%放量。

合成写：未发布源需Bob批准后由Alice原Run续跑；固化冻结与0%候选后，新质量子Run再次等待新审批，报告不可发布；Bob对新子Run另行批准，Alice返回重新读取数据集、候选、回归及子Run最新状态，显式continue，实际新执行/报告通过及100%放量。旧source审批没有授新child许可。可见阶段与HTTP状态留在replay-interactive-ui.json/replay-write-ui.json，截图在shots/。

初轮1/2因F按不存在binding.policy判scope导致waiting区域不渲染，首失败JSON/png/log保留h-initial/。E新增顶层scope/child派发状态、F更新后重启backend；下一轮测试返回审批页后未重新读取dataset/candidate，质量scope校验正确阻断出口，主动中断日志h-ui-accepted.log保留。仅补可见读取步骤后最终2/2通过，未降低产品门禁。

本H未逐一实跑撤权、未知写、并发重投等安全分支，这些由G及父专项另证，不虚算真实UI覆盖。当前为公开合成、单次交互/固定写工具、参考文本及来源一致性，不是通用事实正确性/真实业务效果/R2全量。

自有夹具已停止，3端口均ECONNREFUSED、metadata/令牌父目录SQLite及缓存均移除，h-cleanup.json PASS；最终浏览器context/engine由after hooks关闭。无提交推送，已有模型保留。父另启新环境组合17项与固定候选，不继承本环境数据。
