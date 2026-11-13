# R2端到端主线批：核对、阻断与八角色三槽

用户2026-11-06已要求执行。只完成当前本地合成可验主线，不以23项或agent数量代替出口。源级核对A/H已完成，真实UI基线由root捕获；此前Console39仍16有界/23部分，不继承全链通过。

代表场景：新建无模型/public/无工具附件检索的纯文本Agent；创建配置→隔离草稿调试（私样不作正式证据）→0%显式评测主体预发布→本人正式Run→授权预览/固化→私有集冻结→真实回归→权威quality报告→正比例灰度→运行/审计/回滚。审批用独立合成工具分支验证，不假称此纯文本Agent自然触发审批。

已确认安全桥：Console/Runtime均允许0%+显式评测白名单，正比例仍需质量证据。源级P0：旧失败评测将0%发布按钮误禁；正式Run/序号/候选digest/qualityref缺可信页面交接；现有测试API/DB代办业务不算UI主线证明。

|角色|阻断/出口|独占写文件|
|---|---|---|
|A|9步核对、主线映射、后独审|A报告/主线JSON|
|B|formal最小夹具及全真实UI链（无API/DB代办业务）|verify_s12_workbench.py、新start_r2_mainline_fixture.mjs、新r2-mainline-ui.test.mjs|
|C|安全0%预发布可达、正式质量报告返回发布并重验|AgentLifecycle.vue、新release-handoff helper/tests|
|D|正式Run到质量固化的绑定导航|Chat.vue、Runs.vue、新handoff helper/tests|
|E|质量页来源读取/候选选择/报告返回产品操作链|QualityWorkbench.vue、Evaluations.vue、新quality-flow helper/tests|
|F|当前主体候选元数据API，消除手填digest|新runtime/api/quality_context.py、F backend tests|
|G|创建保存→草稿调试→预发布衔接、明确私样边界|AgentBuilder.vue、DraftDebug.vue、AgentDebugPreparation.vue、G tests|
|H|独立权限/错绑定/未知/全链审查|H新tests/report，不写产品|

root独占Runtime main路由注册、OpenAPI/SDK、全局清单、基线真实UI审计、服务与集中回归/冻结候选。B/F/E先依赖准备；C/D/G随槽释放滚动，A/H首轮核对后召回独审。主agent+最多3子agent，文件唯一作者；不通过减少服务端策略、信任query或自动执行写来打通。

API约定：GET /v1/quality/agents/{agent_id}/versions/{version}/context，经当前签名human与Agent可见授权、只读返回agent_id/agent_version/status/config_digest/snapshot_digest/rollout_percent。与回归相同真实配置摘要，no-store，绝不返回正文/token/ACL主体。来源读取复用GET /v1/runs/{id}读取Agent/version/last_seq/state，最终capture仍本人完成Run重验。

页间仅携带资源ID/版本/序号/报告引用，绝不token或内容；接收页显式应用身份再读取并重验，不因URL授予资格。默认不自动发布/回归。formal夹具阈值1/1仅隔离验收profile，正常部署默认不变。

验收必须含新Agent全真实UI链，网络监听证明操作通过页面产生；正常及0%失败后恢复、越权/错版本/撤权/未知分支。审批另分支真实UI，回滚先具备已验证版本再执行。界面与固定候选迁移/核心/SDK/双端构建集中验收；保留失败日志、未走通出口和完整质量能力外部差异。禁止真实业务/付费/生产/通知/提交推送。
