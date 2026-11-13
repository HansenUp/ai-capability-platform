# R2 Skill选择前端增量

四步第三步新增“读取可选Skill”，只接受已保存版本、当前主体/租户、manifest与依赖授权匹配的后端目录。读取前取得服务端保存快照摘要，核对Skill响应config_digest；未保存工具修改必须通过显式保存底稿后再查询。没有自动保存或发布。

目录空结果仅表示本次没有已核验匹配，不证明全量空目录；403/来源异常清空旧结果并保留错误，不能空成功。已有Skill引用显示“当前未核验”并保留扩展，所选引用仍待保存和发布时再次验证。工具目录仅按真实source.system分组，不将名字猜测为知识库或数据集挂载。上下文压缩方式select已增加明确aria-label，保留父agent新增的人设/输出要求无障碍标签。

## 验证

- Skill新单元16项及原capability-catalog24项合跑40项通过。
- Console vue-tsc --noEmit通过；新增浏览器2组语法检查通过；UTF-8/无null字节、git diff --check通过。
- r2-skill-selection-ui.test.mjs由主agent统一执行，覆盖显式目录选择/保存/扩展保留、拒绝清空及未保存工具不静默查询。此报告不声明浏览器已运行。

后端由r2_approval_evidence负责，本任务未改后端、共享路由、全局清单，未提交推送、真实接入或部署。独立知识/数据集挂载仍无已有可执行契约，页面明确未实现，不做假绑定。

## 文件摘要

- `apps/console-web/src/views/AgentBuilder.vue`: `fde6e26023370206192bb9c58ad6f73f6d8d0dbe0115b6490908ad5ba55ecdde`
- `apps/console-web/src/capability-catalog.ts`: `90e20e69436156bdafc9a2b163a30f3c06a141d76f2f0c40ef65d7d717333263`
- `apps/console-web/tests/skill-catalog.test.mjs`: `ccebaf7656d56dc33f8ee2471445cb47746c96073c4d0bfa311b32a47cc55d1c`
- `apps/console-web/tests/browser/r2-skill-selection-ui.test.mjs`: `083ecc2cc449a143bafbfa67364a4f6af83ca55b5eee7369ae175ed6e56758eb`
