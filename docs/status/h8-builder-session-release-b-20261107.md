# B2：同会话嵌入发布与灰度

新增BuilderSessionRelease.vue、builder-release.ts及测试。父将既有AgentLifecycle.vue拓展embedded/evaluationReference与busy-change/mutation-completed，本wrapper直接复用其原发布、灰度、确认、未知结果只读恢复和质量闸门，不另造状态机。父挂BuilderAssistant并负责后端revision CAS。

首次展开“当前会话发布与灰度”才挂共享View，限定当前agent/version，不显示身份切换/跨目标批量导航。折叠不卸载，未知/pending仍保留并锁其他变更；自身unknown时仍能恢复原回执，避免把全局blocked反锁到自己。props scope变化或身份失效清理本次读取的敏感投影。

短暂human令牌GET当前quality/state及其回归report，校验session/tenant/user、Runtime owner/target/version与UUID，只填quality:引用提示。报告publish_eligible或模型文字不能直接授权发布，原SharedView仍显式只读重算与服务端闸门/人类确认。令牌读取前立即清空，不存储、不写发布参数。

独审发现SharedView新hint watcher调用inspect会重置已编辑灰度/白名单；父修为只改引用并清旧评测结果。5项纯helper与5项HTTP UI通过，包含37%与human:alice意图保留、错target书签拒绝、hint不能自动放量、精确target/隐藏身份批量导航、unknown折叠保留实例和全局锁。类型检查通过。

真实同会话UI首轮1/1通过（9.539秒）：Bob合成草稿保存→实际Mock-harness隔离Run→固化/冻结→同页人工0%候选→当前版本兼容/实际新回归与100%报告→同页读取引用/SharedView重算→人工100%放量。全程未离开builder session，不调用7B planner或目标LLM，不把此链称模型质量泛化。证据session-release-ui-live.log及shots/h8-session-release-*。

该首轮夹具加载于后端新revision CAS前，故当前只证明实际页面/原门禁链，不声称新后端CAS已由此证明。脚本已补最终只读Console行status/percent100/revision、publish/canary各一次及访问路径proof断言，需父重启新CAS夹具后在最终组合执行；新增断言未包含在早期首轮中，不拿旧通过覆盖新断言。

真实脚本h8-builder-session-release-live.test.mjs独立创建场景，未改C原regression脚本。父控制共享View/页面/后端，B已冻结自己的wrapper/helper与HTTP测试；最终固定候选和集中验收由父记录。

新CAS夹具最终专项通过1/1（8.126秒），日志 `session-release-ui-cas-revisions-final.log`。页面实际 POST publish.expected_revision=1、PUT canary.expected_revision=2；最终只读行 published/100%/revision=3，两个写请求各一次、所有访问路径仍为 builder-assistant。证据 `session-release-live-proof.json` 含无凭据请求修订号。首个新增采集断言失败日志 `session-release-ui-cas-final.log` 保留：监听器曾只接 POST 漏记原合同 PUT /canary，业务未改；修正监听方法后单独通过，再按父要求补修订号断言并最终通过。不将重复运行累计为新增场景。
