# R2 local-gaps H独立审查

本批范围依据r2-local-gaps-eight-agent-plan-20261106.md，仅当前新增C审计、Runtime Run列表metadata、D Runs及helper、E模型配置与Builder接线；F/G稳定后补审。旧批测试和截图不计作本批通过。未起服务、浏览器或子agent，未修改产品、共享清单及其他作者文件。

## 已确认风险与修复交接

Builder原syncAdvancedConfig每次高级JSON输入都递增constraintsEpoch，模型组件共用:key=constraintsEpoch。模型pin非法原文尚未emit时，仅修改高级JSON的extension即可重建模型组件、恢复最后有效pin并将validity变真，静默抹去非法编辑。H源级发现并发root，root确认后独立拆modelPinsEpoch，仅load成功显式换源递增；高级JSON变化交由模型组件现有watch/conflict机制。H已补第4独立browser负例，尚未运行，不凭方案宣称浏览器通过。

root另先发现__proto__ alias赋值触发plain object prototype setter而丢失声明，已改Object.fromEntries构造own字段。H已读修复源并补独立browser负例：新增及逐字段填写后，只有显式保存才发POST且JSON保留own __proto__，该发现归root而非H首发。

## 读源结论与实测边界

- C canary/rollback投影只保存状态/别名/harness/config digest、百分比、allowlist数量/摘要；rollback限定100条可见投影但摘要覆盖全部受影响版本。当前权限由结构化_resource精确归属核验；before/after不复制prompt、config或ACL正文。assignment身份列表是该管理审计显式内容，不把它误称通用正文脱敏。
- Runtime列表先执行租户、主体/管理员及保留合成profile隔离，再套游标/limit；新增mode来源durable，耗时仅终态且finished-created非负安全整数，明确含等待。不读取事件payload，不返回推算usage/cost。游标不作为权限凭据。
- D列表下一页替换窗口并清diagnostic，不累加全局统计；rowTokens要求精确Run、精确last_seq、complete===true及非负安全整数。未知/非法值不显示成0；旧诊断不跨Run/序号使用。未决恢复/定时写仍沿用上批门控，本批不重复宣称上批用例已运行。
- E pin声明检查与Runtime边界一致：可变标签/不匹配alias/未知字段阻断；普通预算编辑不应擦非法原文。组件validity纳入Builder跨步及函数级save验证，声明不等于网关已核验。

本批独立实跑：services/console-api/tests/test_r2_local_gaps_h.py 1 passed，1既有Starlette DeprecationWarning；用真实Console DB/API验证新canary before/after不含prompt/config/token/ACL原文，分页旧游标在撤权后为空且next_before_id=null，旧详情404。apps/console-web/tests/r2-local-gaps-h.test.mjs 1 passed：当前窗口/Run/seq/完整性绑定、陈旧诊断及错误耗时scope拒绝。未跑全仓或作者完整套件。

## 独立浏览器交接（NOT_RUN，root集中执行）

apps/console-web/tests/browser/r2-local-gaps-h.test.mjs共4项，node --check通过：

1. 非法pin原文经普通预算编辑、跨步与requestSubmit仍保留且零写。
2. __proto__模型alias作为own JSON字段保留，只有显式保存才写，扩展不丢。
3. Run下一页只计当前窗口，替换前页行；列表夹带tokens不作为计量显示。
4. 高级JSON仅改extension不得通过组件重建抹掉非法pin原文，仍禁下一步且零写。

以上使用HTTP fixture，只证明UI/契约边界，非真实模型、生产IdP或业务成功。尚无本批实际view_image截图审查；F/G与最终截图待主agent稳定交接。功能差距与39项状态不据这些定向用例升级完成。


## F/G最终独审与同轮计量缺陷收口

H发现Chat原contextMeter向后找任意带meter的旧model.request，而contextBudget找最新model.request；最新请求缺meter时会把旧计量与新预算错配。Runtime inspector也向后找旧meter，Runs另从events找最新预算，存在同类错配。最小事件序列：request#5含旧meter/budget999，request#6缺meter但budget123，旧逻辑仍画旧meter对照新123。此为计量绑定缺陷，不是权限泄漏，不据旧图宣称最新请求真实计量。

root已新增requestContextEvidence和后端_context_evidence：优先最新model.request同payload原子读取meter/budget，缺meter即null；仅无任何model.request时允许actual-request-context-v1 assembled且budget=null。Chat接同一computed，Runs用同一诊断返回的context_metering/context_budget，不再混events。H已读修复源，并独立新增5项Runtime测试（3纯函数、2真实签名HTTP参数化）；在working Run追加seq5/6，校验最新缺meter/有meter的配对及外主体403/404不泄漏。实跑5 passed，1既有Starlette warning。前端H node现2项实跑通过；Ruff检查修复/格式通过。上述测试只针对本批修复，不复用上批结果。

G源级复核：structureResult精确绑定agent/version与结构检查范围；选中版本、草稿、引用、刷新和身份变化清空旧检查；异步结果还核generation和选中对象一致。回归证据仅当前引用匹配、formal/runtime-quality-v1/passed才标子集，并不授予最终发布；失败/不可核验保持阻断或重验，不以开发flag冒充真实语义回归。本次未确认G新增权限/未知转通过缺陷。

## 本批实际截图独立检视与冻结边界

H通过view_image实际查看本批shots以下9图：f-context-1440.png、f-context-390.png、release-checklist-1440.png、release-checklist-390.png、budget-controls-1440.png、budget-controls-390.png、run-window-1440.png、run-window-390.png、actual-context-meter.png。目录为docs/evidence/r2-local-gaps-20261106/shots，未拿旧批图替代本批证据。

- F组件fixture图：1440清楚呈现七分区独立条、总量50估算/总上限100与历史分区7超过独立上限5；明确不是百分比分配/付费用量。390单列可读，但截图是viewport，仅到记忆分区开头，不能声称后续消息封装与来源表已在图内验证。actual-context-meter展示有数据的337估算、工具116、检索187、总上限100000与检索上限20000，来源表折叠；只证明该合成输入计量卡布局，不证明真实provider计费或新同轮负例浏览器通过。
- G checklist1440各项范围、子集通过、发布/执行重验、未接真实语义规则与引用未核验同时展示；390摘要与长digest可换行，检查项/证据列可辨，右侧范围列依赖局部横滚，截图没有证明同屏全部内容。无全项绿色通过汇总。
- B预算viewport：1440显示并发3、总输入20001与未配置分区上限、原生滑杆/数字框；390单列但只到总预算数字框，不能以此图证明全部七分区滑杆与非法原文状态视觉完成。该图显示的是配置上限而非实时占用，文案有明确区分。
- D run-window1440显示当前页1项working，耗时/成本未知、同序号诊断Token17；390当前窗口文字可读，表格右侧需局部横滚，图内未显示Token/耗时列，不把它声称移动所有列完整可见。正常有数据窗口证据与权限拒绝/未知锁证据分别记载。

这些有效截图中未发现可直接确认的阻断视觉缺陷。当前只关闭已查看有界状态的视觉证据缺口；未查看子视图、来源表展开、全流程及23项功能差异不升级完成。root通报新19browser此前通过，独立4负例包含其中，但最终同轮修复后组合仍由root回填；H未启动浏览器、服务或全仓测试，不推定最终29文件总数。H当前可释放，全部新增文件交root统一集成。


主agent集中结果回填：新私有DB最终29文件129/129浏览器通过，新批19项包含其中；Console641、单元684通过；最终计量/Run元数据/inspector26定向通过（其中H5真实绑定/HTTP）。Runtime全量1377/10环境跳过发生在最后selector修复之前，不能冒称该全量为修复后重跑；修复后范围由26专项及固定候选核心覆盖。结果仍仅有界增量，不升级16/23或R2整体状态。
