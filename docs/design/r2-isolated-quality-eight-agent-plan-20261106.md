# R2真实隔离草稿及工具、附件质量链（2026-11-06）

用户授权八角色三槽继续主线。实际缺口：旧草稿只直接调用Echo Mock且非Run；工具config/tool事件被capture/regression全拒；现有合成TXT附件经真实ContinuationInput输入，但质量链未绑定附件身份/内容/登记证据。目标是同一来源真实执行→显式预览固化→冻结→实际重新执行→报告→发布，保留授权/未知/撤权与失败出口。

|角色|出口|唯一作者范围|依赖|
|---|---|---|---|
|A|未发布草稿冻结快照经真实runner隔离执行，不发布|新draft_execution服务与测试|既有DebugAttempt/runner|
|B|本地合成只读ticket工具权威调用与结果证据|新quality/tool_evidence及测试|真实broker/context证据|
|C|现有合成TXT附件授权/内容/登记重验及重放|新quality/attachment_evidence及测试|ContinuationInput|
|D|草稿显式模式/执行/真实Run来源及固化入口|DraftDebug及draft专属helper/组件/测试|A+父API|
|E|工具/附件固化、冻结、回归与报告产品交互|QualityWorkbench/quality-chain、Builder必要配置组件与测试|B/C/F契约|
|F|工具/附件/隔离来源接现有质量服务/报告/兼容预检|quality共享服务、api/quality_capture、api/quality_regressions、api/quality_context及测试|B/C/A|
|G|独立授权/篡改/未知重投/写工具拒绝审查|新安全测试与报告，业务只读|功能集成|
|H|新增真实UI主线及独立集成验收|新browser测试与报告，业务只读|前后端完成|

首批A/B/C，空槽优先F接质量闭环，再D/E产品交互，最后G/H滚动。最多3活动子agent，禁止再委派。共享runner/events读取、draft API/Console签名代理、SDK/迁移/夹具、全局清单及最终候选归父；文件唯一作者，不重建审批发布状态机。

明确本地有界：只读无外部效果合成ticket工具，拒任意写工具/审批绕过；已有合成UTF8 TXT≤3、逐个4096bytes，不扩PDF/OCR/真实文件平台；本地已锁定RAG模型可用于隔离草稿，不接付费或真实业务。Run绑定不可变草稿、本人/租户且单次CAS执行，未知不重投。兼容旧Mock协议与RAG质量，不降低发布门槛。

八角色/测试数量不等同R2全部完成。最终固定候选与真实UI、失败/撤权/未知出口分别计证；不提交推送。
