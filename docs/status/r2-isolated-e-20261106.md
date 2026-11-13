# R2工具与附件质量产品交互 E（2026-11-06）

已交付，等待父统一真实整链与固定候选验收。未修改API、SDK、DraftDebug或全局CSS，未提交推送。

- 新source-quality.ts严格解析工具schema/调用顺序、参数结果hash，附件名/bytes/hash/原Run登记，以及来源报告逐例判定与all-cases分母。拒原始工具参数/结果混入metadata、交叉Run附件、工具/附件组合及错政策/不完整报告；未知报告可显示但无发布资格。
- QualityWorkbench在显式预览、固化回执及正式报告分别展示来源摘要；工具不复制参数结果正文，附件实际正文仍在本人核对的冻结input。现有字段/身份/版本变化清旧数据与未知写锁保留。
- Builder新增显式“启用本地只读工具质量策略”，仅已选择ticket.get/search可用；只写quality_tools.policy，不替换工具/不自动授予权限或放量。混合来源/写工具/Skill等组合阻止保存，保留用户高级JSON供修正。
- 修复RAG草稿保存后调试入口被隐藏的旧限制，开放原“调试此已保存草稿”入口，提示显式选择真实隔离模式；保留正式0%候选桥。

唯一作者文件：views/AgentBuilder.vue、components/QualityWorkbench.vue、quality-chain.ts；新增source-quality.ts、components/SourceQualityEvidence.vue、tests/source-quality.test.mjs与browser/r2-isolated-quality-source-ui.test.mjs。

验证：新增6+既有13单元19/19（e-source-unit.log）；新增4+既有7页面契约11/11（e-source-browser.log，11.37s）；vue-tsc通过（e-source-types-final.log）、git diff --check通过。页面测试明确HTTP mock，不冒充实际工具执行、上传、回归或发布。共享fixture仅复用其Vite地址，独立浏览器/context已关闭，无自有后台服务。

边界：仅本地合成只读ticket工具和现有合成TXT上传路径，工具与附件分别建集，非通用模型/工具质量、任意文件平台或DLP；真实端到端与当前服务授权由父/F/G/H统一计证，R2整体未完成。
