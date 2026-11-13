# R2功能收口 A：搭建与配置

结论：本地页面契约及类型检查通过。已有四步表单、显式保存、授权目录、扩展字段保留和未保存离页提醒继续复用，未重复建设。

本次核对发现：Builder仅注册离开路由保护，同组件仅改变agent/version查询参数时不会重新加载。浏览器导航复用页面时，旧Agent配置和保存基线可滞留，未保存确认也不触发。

已实现：
- agent/version同路由切换时确认未保存或未知写结果；忙碌时阻止切换。
- 接受切换后重新读取权威Agent列表并选择目标版本；先清空旧表单、挂载、模型展示、目录令牌、保存基线与步骤。新目标读取拒绝时不残留旧配置、不提供保存/调试入口。
- 新增“放弃改动并重新读取”操作，明确确认后只读恢复服务端版本；取消则保留编辑。未知写结果保持原有只读核对流程，不开放该恢复按钮。

文件唯一作者范围：`apps/console-web/src/views/AgentBuilder.vue`，新增`apps/console-web/tests/browser/r2-functional-builder.test.mjs`。共享入口/API/SDK/CSS未修改。

验证：
- 新页面契约3/3：同组件切换确认与目标重读、显式放弃读回、拒读清理禁写。日志`docs/evidence/r2-functional-20261106/a-builder-browser.log`。
- 既有保存选项、能力目录、权限和窄屏回归9/9：`a-builder-regression.log`。
- `node apps/console-web/node_modules/vue-tsc/bin/vue-tsc.js --noEmit -p apps/console-web/tsconfig.json`通过，`a-builder-types.log`为空且exit0。
- `git diff --check`通过。

上述浏览器验证使用mock HTTP；新增同组件导航由测试直接调用Vue Router模拟，不作为真实后端整链业务证据。首次测试Vite根目录设错产生HTTP404，保留`a-builder-browser-before-root-fix.log`，改为Console根目录后原样3/3通过。临时Vite仅绑定127.0.0.1:5189，完成后关闭；未创建业务数据库或令牌。

仍保留完整组织树、正式IdP、跨服务发布一致性和原型全部交互差异，不能据本批将Console39/R2标为全部完成。真实整链由父agent统一验收。无commit/push。
