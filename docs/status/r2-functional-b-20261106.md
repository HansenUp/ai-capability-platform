# R2 功能收口 B：调试与执行

范围：console.debug.01 / console.debug.05，及从保存草稿进入正式候选的操作衔接。仅本地合成，不扩模型或Runtime执行能力。

## 已实现

1. 草稿页面从实际读取的配置识别本机Echo不支持的RAG、知识/数据挂载、Skill、非echo工具、预算/执行/严格输出配置；逐项解释并禁用Mock登记。读取草稿快照后仍可通过既有0%候选入口显式验证实际能力，不删除配置、不用Echo声称执行挂载能力。此识别只作页面引导，服务端快照/权限重验仍权威。
2. 手动编辑令牌立即清除旧身份、快照、输出与发布入口；已有未收口登记保留原ID和未知锁，重新核对身份后从本人账本恢复，不重发执行。
3. 已确认回执后切换另一草稿，清除旧回执/事件与固化确认，避免旧来源匹配条件使新草稿0%候选入口一直禁用。重新读取快照发现摘要变化同样清除旧已确认输出；未确认回执仍保留原有禁止切换约束。

## 文件边界

- apps/console-web/src/views/DraftDebug.vue
- apps/console-web/src/draft-debug-readiness.ts（新）
- apps/console-web/tests/draft-debug-readiness.test.mjs（新）
- apps/console-web/tests/browser/r2-draft-debug-ui.test.mjs

未改Builder、Quality、Release、共享入口/CSS、SDK或Runtime。

## 验证

- 22项draft helper/receipt/route单元通过。
- Console vue-tsc --noEmit 通过（直接使用已安装本地可执行文件）。
- 页面契约共6/6通过：既有3项及新增RAG前置阻断、令牌切换与跨草稿继续主线3项。最终日志 docs/evidence/r2-functional-20261106/b-debug-browser-final.log；此套HTTP mock测试不冒充真实端到端主线。
- 首次页面验证5通过/1失败，原生label包含select选项使精确可访问名称不稳定；为真实select补齐aria-label后原样6/6通过。初始失败日志b-debug-browser.log保留。

## 边界

草稿仍为隔离Mock，不含正式RAG模型调用；正式能力沿用显式0%预发布、评测白名单与正式Run。未解决通用未发布草稿的实际模型/工具隔离执行契约，不将本批引导完善称为该能力已支持。未commit/push。
