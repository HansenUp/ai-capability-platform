# R2主线功能收口统一验收（2026-11-06）

结论：本批本地合成主线功能增量统一验收通过。八角色三槽完成；新增真实UI2/2与旧主线7/7通过，固定候选、迁移和构建通过。R2整体仍未完成。

主线未偏离：复用已验生成式RAG与质量发布基础，消除目标/身份切换旧数据、草稿能力误试、跨版本用例兼容预检、发布证据、Run诊断及审批历史操作断点。不新增模型或算法，不扩R3。

A搭建同组件目标切换/放弃重读；B草稿Mock适配前置阻断、身份失效及已收口切换；C冻结集兼容服务；D发布目标切换及旧证据清理；E运行身份/定位失效和晚到诊断；F审批同Run历史定位及审计筛选；G兼容预检产品交互；H独立review与真实UI。主agent负责HTTP契约、SDK/共享接线和统一复现。各报告docs/status/r2-functional-[a-h]-20261106.md。

兼容检查不生成/评分、不改冻结集，只说明当前候选能否复用。ready仍需真实回归报告；不兼容明确重新执行固化；检查为显式可选，不放宽既有服务端回归、报告和发布校验。

新增真实UI：同Agent一集v1/v2各实际回归并100%放量；keyword来源冻结后v2移除挂载，预检recapture_required且授权/回归按钮禁用并给当前候选重新固化入口。无HTTP/DB代办业务。旧主线兼容另计证。

保留边界：Console39仍16有界/23部分，181编号不变；草稿Mock非真实挂载执行；工具审批与质量为独立分支；一般语义、人工golden、完整红线、正式IdP、生产计费/调度与跨节点工件仍缺。R2整体未完成，无提交推送或生产操作。

## 最终统一验收

|范围|结果|本批证据|
|---|---|---|
|新增真实产品UI|2/2；一冻结集跨v1/v2产生新回归与报告放量；keyword RAG移除挂载需重固化且不执行无效回归|h-mainline-ui.log、h-acceptance.json|
|旧主线真实产品UI|7/7；原创建/审批/回滚、keyword、合成三模式、预训练三模式、生成与严格事实评测发布均通过|mainline-ui-compatibility.log|
|新增页面契约|6文件23/23；HTTP mock契约与实际整链分开计证|browser-functional-final.log|
|Console完整后端|659通过/1既有warning|console-full.log|
|前端单元|695通过；Console/Portal，未重跑Desktop|web-unit.log|
|API契约/消息|116通过/1既有warning|api-contract-final.log|
|新增复用服务与签名HTTP|18通过/1既有warning|parent-reuse-api.log|
|SDK/候选校验器|90通过|sdk-verifier.log|
|静态检查|新增服务/API两生产模块mypy、Ruff通过|parent-mypy.log、parent-ruff.log|
|固定候选|1407文件、63核心测试文件：820通过/2非模型环境跳过；240第一方模块来自候选，工作区逃逸0|candidate-reproduction.json、candidate-reproduction.logs|
|冷启动与构建|Runtime0022/Console0010_agent_revision及init_db；SDK和Console/Portal类型及构建通过，无skip-build|candidate-reproduction.json|
|清理|两套父拥有fixture6端口关闭，令牌/私有DB/缓存移除；作者浏览器与临时Vite已关闭，本地4模型保留|service-cleanup.json及各角色报告|

源码归档/private/tmp/r2-functional-20261106-candidate.tar.gz，新增24/修改18/删除0（相对上批1383文件）。19历史桌面诊断排除保持；三动态状态/报告文件排除列于manifest。最终源码0漂移。严格模型测试复验既有本地Embedding/重排/Qwen/NLI，缺权重不以skip冒充通过；不是全Runtime或全平台重新验收。

过程与修复：A首次Vite根错误、H两次成功码/disabled控件断言错误均保留初始日志，只修验收操作；B首次草稿选择器可访问名不稳定，在真实产品补aria-label后原样6/6通过。H独审发现E晚到旧诊断回填，E加入Run ID与选中对象双重校验，新增竞态契约与统一页面组均通过。父HTTP测试初次主键查询用法错误已修，最终真实签名18项通过。未放宽产品阈值或发布规则。

父实际查看新版本复用放量与需重新固化截图，结合UI操作wire/权威读回验证；截图中操作后质量提示会因重新读取而清空，截图本身不替代报告/持久状态证据。

后续仍按Console主线功能排序：未发布草稿真实模型/工具隔离执行、工具/附件正式质量来源与恢复契约、剩余本地原型交互；正式IdP、生产计费/调度、跨节点共享工件与真实连接器单列，不以继续扩模型算法抢占主线。Console39仍16有界/23部分，非总体完成比例。

固定候选7条warning：1条既有Starlette弃用、5条anyio标记注册警告，以及既有嵌套lifespan清理用例中的aiosqlite事件循环已关闭线程回调。对该用例和SQLite清理/engine生命周期8项以线程warning作error定向复核全部通过，未重现该线程警告；原组合记录保留，不能据隔离通过称已根除偶发清理警告。未为此改动生产或夹具源码。见warning-audit.json及sqlite-cleanup-warning-audit.log。
