# 同会话从已发布源复制新版本

组件 `BuilderVersionFork.vue` 与独立 helper `builder-version-fork.ts` 已交付。父仅在实际 published baseline 挂载。source GET 只接受当前tenant/human/session/agent/version绑定的权威source_digest，不由浏览器计算。用户显式填写new_version并确认复制后，POST固定UUID/version/digest；成功只切换真实新会话待确认提案，不确认保存、不发布。

写前sessionStorage只保存UUID/new_version/source_digest，key绑定tenant/human/source session/agent/version。令牌立即从输入清空且不存储。断连、坏JSON、不可核验scope和未知404保留原nonce，只允许GET原回执；刷新也不重POST、不新nonce。腐坏最小记录保守锁定；确定无effect的业务拒绝待与后端稳定合同对齐后提供重新选择出口。

专项验证：4项helper通过，3项HTTP browser mock通过，vue-tsc通过。HTTP覆盖成功只提案、丢响应刷新单次POST+原UUID GET恢复、错human回执不切会话不解未知。HTTP只是传输与界面合同，非真实持久/发布证明；证据version-fork-http.log。

真实独立脚本 `h8-builder-version-fork-live.test.mjs` 已写并静态语法通过，尚未运行，等待父/C接路由新夹具。脚本复用页面真实Mock Run→质量→0%→100%作为既有发布前置，再新增页面fork v2→实际待确认差异→人工保存；断言原v1整行仍published100% revision3，新v2draft revision1保留权威源完整四字段，fork后无额外Runtime debug或发布。前置链不重复计为新增场景，不调用planner/目标LLM。

后端已明确三个创建前且尚未flush的无写拒绝码：source_changed、target_exists、source_not_published。UI仅在这些code且no_effect=true的400/409/422响应清当前nonce/digest并要求重新核对源；其余409、GET404、5xx、坏JSON和断连仍保留未知只读。同UUID原成功意图冲突不视作无effect。5项helper、4项HTTP最终通过，日志version-fork-http-final.log；vue-tsc通过。腐坏storage仍保守锁，不自动删除可能持久成功意图。

真实新匹配夹具最终1/1通过（9.427秒），日志version-fork-live-contract-final.log、version-fork-live-proof.json。页面发布前置之后，fork生成新session和pending proposal，Agent v2尚不存在；人类确认后v2为draft/revision1且完整四字段与v1一致。原v1整行保持published/100%/revision3，fork/save阶段无新增publish/canary/debug请求。平台inactive draft的canary元数据默认100，本次不更改全局默认；该值不是实际Runtime放量，报告不声称v2已发布。

前三次失败完整保留：第一次同步读URL早于路由完成，补精确等待后发现实际产品阻断（嵌入SharedView对父合法会话同步的只读busy误拦截）；父修为精确sessionId且无pending/unknown的合法同步放行，B wrapper传入sessionId。第三次脚本误假设draft默认canary0，父裁定按既有inactive metadata100合同核对；没有删除status/源版本不变/无新增发布写等核心断言。前三次不能计作业务通过，最终新场景单独通过；前置发布链不累计新场景。

终态恢复已补：另一标签确认后completed必须核实际result快照agent/version/tenant及正revision；cancelled仅只读进入已取消会话，不重新创建或保存。unknown/executing继续保留原nonce核对。helper6/6、forkHTTP6项与原releaseHTTP5项组合11/11通过（日志version-fork-terminal-release-http-final.log），原unknown折叠全局锁仍通过；类型检查通过。初版pending-only说明由本段更新。
