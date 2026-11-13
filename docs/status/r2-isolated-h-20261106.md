# R2真实隔离草稿与来源质量：H独立真实UI验收

结论：三条新增真实产品主线最终新进程组合3/3通过、0失败、0跳过，65.98秒。最终固定候选和兼容组合由父统一验收，不据三条本地代表场景称R2整体完成。

唯一作者：`apps/console-web/tests/browser/r2-isolated-quality-mainline-ui.test.mjs`及本报告/本批证据。业务代码只读，未改其他作者测试或全局清单。

验证出口：

1. 合成TXT建神经索引并固定本地Qwen，保存草稿后显式真实隔离执行、读取实际生成与引用、本人确认；未发布前固化冻结，再0%正式候选、同冻结集实际回归、新报告与放量。
2. 显式只读ticket工具质量策略，未发布草稿经真实broker执行后固化冻结、0%正式候选及新实际工具调用回归、来源报告与发布；另验证写工具草稿前置拒绝。
3. 现有隔离会话合成TXT实际上传与执行，固化附件登记/正文来源，冻结后实际子Run重放相同正文，来源报告与发布。

脚本仅通过可见产品DOM执行业务，不使用page.request、HTTP route替换、SQL/API代办或隐藏响应正文；fixture仅提供本机地址和合成身份，wire只记录method/path/status。测试失败与产品缺陷分别保存，不改门槛以取得通过。模型、工具与附件均保持本地合成边界。

## 首轮记录

首轮三条均未通过，原日志、JSON与失败截图以`.initial`或`-initial`保留。RAG脚本漏了既有流程对异步“已在表单绑定固定RAG索引”完成提示的等待，过早保存空配置；真实Run如实没有`rag.retrieved`，未将此结果冒充RAG执行。已补明确完成等待，并将Builder快速操作可能丢挂载的竞态告知父agent，父确认该快速保存确为产品竞态，正在补ragBusy操作防护及独立延迟页面契约；H未改业务代码，也不以脚本等待掩盖此缺口。工具场景随后被前一条未收口的真实本人账本锁阻止；通过产品页面显式ACK已知COMMITTED的H原登记，清理记录为h-initial-attempt-ui-cleanup.json。附件脚本误将仅RAG/资源配置才出现的资源发布令牌字段当所有Agent必填，已按实际条件仅在字段存在时填写。以上未改产品门槛、执行结果或业务状态机。


## 第二轮与最终结果

第二轮附件整链已通过；RAG与工具实际隔离执行/来源/ACK均成功，但脚本在router-link点击后立即读取URL，异步导航尚未完成，预期run参数暂为null。仅补质量来源输入出现的完成等待，未改产品。第二轮日志/JSON保留为`.attempt2`。

最终新进程三条完整组合通过：

|链路|结果|独立证据|
|---|---|---|
|真实Qwen/神经RAG未发布草稿→实际生成与编号引用→本人ACK→未发布时固化冻结→0%正式候选→同集实际新回归→报告与100%持久放量|通过，56.95秒|isolated-generative-ui.json及isolated-rag-{capture,frozen,report,released}.png|
|ticket.get真实broker未发布草稿→逐调用摘要固化冻结→0%正式候选→新实际工具调用回归→来源报告与100%放量；另写工具草稿在登记前明确拒绝|通过，4.43秒|isolated-tools-ui.json及isolated-tools-{capture,frozen,report,released}.png|
|实际合成TXT上传/扫描/会话Run→原正文/登记证据显式固化冻结→同正文新子Run→附件来源报告与100%放量|通过，3.72秒|isolated-attachments-ui.json及isolated-attachments-{capture,frozen,report,released}.png|

H实际查看最终工具和附件完整报告截图：两者均显示1选定/1可核验/1通过、真实新子Run、当前候选和数据集摘要；工具仅展示ticket.get参数/结果hash，附件显示51bytes合成TXT及原上传摘要，界面明确不是通用工具/文件质量或DLP。RAG在真实草稿native来源区断言生成回答、30个月与[1]引用，原始生成模型权重/完整语义边界沿既有模型锁和父最终候选复验，不冒称新通用事实保证。

所有业务动作仅可见页面操作，无page.request、route替换、SQL/HTTP代办；仅读取fixture身份文件，令牌不入日志。两条draft链在固化冻结前断言浏览器没有任何publish写请求。H没有自有后端服务，所有拥有的浏览器/context均已关闭；临时恢复脚本已删除。父共享fixture仍归父清理。新脚本与H报告已停止修改，可纳最终候选。
