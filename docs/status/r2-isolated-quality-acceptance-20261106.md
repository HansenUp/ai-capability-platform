# R2真实隔离草稿、工具与附件质量统一验收

结论：本批本地合成真实隔离草稿及工具/附件来源质量链统一验收通过。八角色三槽完成，最终新库真实UI12/12、页面19/19、固定候选及迁移/构建通过。R2整体仍未完成。

主线未偏离。本批补未发布草稿冻结快照走真实runner、权限/预算/并发与来源账本；显式模式不写/发布AgentVersion，不进入正式流量。未知执行保留原Run绑定，不重投。只读合成ticket工具和已登记UTF8 TXT实际正文接入显式预览固化/冻结、实际新子Run、权威来源报告、Console质量闸门与发布。

工具来源固定真实组装schema和请求→决策→执行→结果事件、参数/结果摘要及当前策略。TXT保留实际冻结正文，并重验原上传/会话/登记/内容/授权；伪JSON不当普通文本放行。服务侧报告不伪造JWT或角色，仅明确owner/unrestricted授权，任一未知/未验证/失败不能被平均通过率稀释。精确文本与来源回归不是通用工具答案事实正确率。

独审修复：worker异常投递不再加载同名正式版本；回归子输出taint/非public/隐藏thinking拒发布；所有真实草稿回执GET/POST采用当前来源权限重验，失权仅保留无内容的ACK元信息，events/stream拒泄露；旧Mock case拒真实Run。初始反例保留。父补撤权投影清旧UI与Builder异步挂载未完成禁切步/保存，延迟响应契约通过。

首次H生成场景快速保存实际未挂载，原失败保留，不称生成成功；修复产品竞态后另验。H其他初始失败包括未ACK遗留锁、条件令牌字段、异步路由等待，均按产品完成步骤修验收，不代办业务。H最终独立3条真实UI65.98秒，原IDs/截图保留independent-h；父统一新组合会刷新根isolated前缀，分开计证。

边界：真实隔离限本地已锁定模型/RAG及只读合成工具；写工具、交互草稿、任意provider/native、组合来源、真实文件/多格式/DLP、完整红线与生产组织/调度/计费仍缺。Console39仍16有界/23部分，181编号保持，R2整体未完成。未提交推送。

首次固定候选组合出现17项失败，主动中断收集完整失败摘要并保留旧archive/manifest/report/日志；根因是新增工具测试夹具结束时把会话级策略传输置None，导致后续审批/凭据/原评测失败关闭。仅修测试夹具按monkeypatch恢复原传输，正式策略/发布门槛不改；同顺序前缀744通过/2环境跳过。另澄清draft API模块docstring的旧Mock与显式real分支描述，未改业务逻辑。最终必须新归档完整复现，不沿用中断结果。

第二候选核心994通过/1失败/2跳过：旧NLI安全长用例在恢复reference后报告未恢复eligible，原断言没有JSON原因。source默认JWT仅300秒，而CPU模型重复故障/恢复检查可能跨该时限，HTTP宽限内读报告仍会因RAG严格过期重验被阻断。只读独审未发现新增来源分支或状态缓存影响旧RAG；该用例改为显式签发1h合成身份，并明确验证过期身份拒绝、换新身份恢复，原用例定向1/1通过228.23秒。生产过期/发布规则不改；未捕获旧请求expiry，不能将推断冒称逐请求证实。第二失败归档/日志保留，最终另新归档完整复现。

## 最终集中结果

|检查|最终结果|本批证据|
|---|---|---|
|新库真实UI组合|12/12；新增未发布生成RAG/工具/TXT三链，兼验原版本复用、审批、回滚及各RAG模式|mainline-ui-final.log|
|新增页面与挂载竞态|4文件19/19；HTTPmock契约与真实UI分开计证|browser-isolated-final-with-race.log|
|Console完整后端|673通过/1既有warning|console-full.log|
|Console/Portal单元|706通过，未重跑Desktop|web-unit-final.log|
|API契约/消息|116通过/1既有warning|api-contract.log|
|SDK/候选校验器|90通过|sdk-verifier-final.log|
|独立反例|12/12；worker错快照重投、非public子响应误放、撤权真实回执泄漏三组原反例均修后复测|g-security-final.log、g-independent-findings.json|
|真实读取与流|新API4+独审12组合16通过；包含源撤权拒流与旧Mock case拒真实Run|parent-private-read-final.log|
|长耗时模型身份恢复|原样安全主逻辑、1h明确测试JWT，含过期拒绝及新身份恢复，1/1通过|semantic-recovery-long-identity.log|
|固定候选|1436文件、74核心测试文件：995通过/2非模型环境跳过/6warning；256第一方模块来自候选，来源逃逸0|candidate-reproduction-accepted.json及.logs|
|迁移与构建|Runtime0022/Console0010_agent_revision及init_db；SDK和双端类型/构建通过，无skip-build|candidate-reproduction-accepted.json|
|清理|3套父拥有fixture9端口关闭，合成JWT/私有DB/缓存移除；所有浏览器关闭，既有4模型保留|service-cleanup.json|

最终归档/private/tmp/r2-isolated-quality-20261106-candidate.tar.gz；相对1407文件候选新增29/修改30/删除0。19历史桌面诊断排除保持，三动态状态/报告文件列于manifest。最终源码0漂移，668个Python源文件严格UTF8/NUL/AST扫描通过。C helper追加区曾损坏，原作者恢复并保留原bin/失败日志，未带入候选。既有模型严格要求执行，缺模型不以skip通过；不是全Runtime或全平台重验。

最终业务UI使用冷启动最终功能代码；随后归档修正仅测试夹具策略恢复、长模型测试身份以及模块说明，未改UI/运行/发布业务逻辑。旧独立H三链65.98秒原证据存independent-h；根isolated前缀为父12组合最新IDs/截图。父实际查看最新工具、附件1/1/1来源报告及未发布RAG冻结图，结合UI wire与持久状态验证。

两次失败候选都保留，最终从新归档完整重跑，无拼接中断通过率。canonical candidate-reproduction.json为成功原件副本，失败原件/日志仍独立保留。生产身份/授权与发布阈值未为测试降低。

本批关闭的是草稿真实执行及只读工具/TXT正式质量来源阻断。真实工具路径在合成model-free适配器下走正式broker，不是外部业务或生成模型自主选工具；TXT是已登记真实正文，不是artifact/OCR平台；质量是有界来源与精确最终文本，不等同通用事实正确率。写/交互草稿、任意provider/native、组合来源、多格式/DLP、人工golden/通用语义与生产组织/调度/计费继续单列。Console39仍16有界/23部分、181编号不变，无提交推送。
