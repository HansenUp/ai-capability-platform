# R2 mainline H首轮独立核对

本轮只读审查正式质量链及首次Agent主线，不修改产品、不起服务/浏览器、不跑全仓或子agent。判断来自当前源代码和测试阅读；不是已完成浏览器复现。父任务实际浏览器结论另记。本报告不沿用旧批通过数。

## 主结论与最小阻断

后端不存在“必须先有质量报告才能获得第一条来源Run”的固有循环：Console允许0%加非空评测白名单的预发布，不执行对外放量闸门；Runtime质量门槛也只在percent>0或显式quality引用时核验。白名单主体可以取得该不可变版本并运行，再形成质量证据。该通道是受限评测执行资格，不是评测通过或对普通用户开放。

已确认一处源级UI主线阻断：AgentLifecycle在formal模式、无报告引用时点击“只读重算评测结果”必得到blocked；模板“检查并发布”无条件disabled=evidenceBlocked。用户随后改为0%并填评测白名单，按钮仍被先前失败禁用，无法首次预发布。prepare本身却通过requiresReleaseEvidence仅在percent>0要求证据，按钮与实际契约不一致。换选版本/修改引用可偶然清掉旧evaluation，但不应把这种隐含绕路当产品闭环。它是当前首次主线的最小修复点；未发现应凭源码认定为安全事故级P0的其他漏洞，不能虚构P0。

建议将按钮禁用条件与requiresReleaseEvidence统一，仅对需要证据的publish/canary且证据失败时禁用。0%仍必须显式非空完整主体白名单、明确确认、服务端权限/不可变快照/模型协议重验；0→正比例仍必须由Console formal及Runtime质量双闸当前核验。不要以关闭formal、eval_passed=true、假报告或预置业务Run修这个问题。应补负例：先产生无引用blocked→0%+本人白名单仍可预览预发布→非白名单读/建Run拒绝→未有报告0→100被拒。

## 安全首次闭环的实际依赖

1. Builder保存配置得到Console draft。草稿调试台的独立Mock调试回执不是正式Run，不能作为quality capture来源。需明确区分“草稿试跑”和“0%评测预发布后试跑”。
2. 发布页选择精确Agent/版本，以0%和human:本人主体白名单预发布。Console main.publish中percent>0才_check_release，percent=0无白名单拒绝；随后推送不可变Runtime快照并发布。Runtime admin._check_quality_release也允许无quality引用的0%，不会要求尚不存在的报告。
3. 评测主体在Runtime Agent访问范围内且精确命中0%白名单，才可创建正式Run。messages._load_agent与rollout.in_allowlist保留该限制，非白名单看不到可用版本。Chat工作台通过登记→显式执行→本人ACK生成真实持久化Run；新建请求按主体选版，登记回执展示选中版本/快照。首个新Agent只有这一个0%版本时选版无歧义；已有多版本时必须核对登记选择，不把输入Agent ID等同指定版本。
4. capture要求本人同租户、completed且expected_last_seq精确、完整连续事件、run.created的quality-source-v1与当前配置/执行快照一致、持久化单条纯文本初始消息指纹以及唯一model.response。只接受model-free/public无工具/Skill/检索/附件/隐藏上下文的有界来源；无来源证明或改过配置均拒绝。不能从普通页面文本/草稿输出手工拼Run来源。
5. 用户预览脱敏并明确同意固化；创建同Agent私有数据集、加入capture ID并冻结。冻结数据集和候选版本/配置摘要作为回归输入。候选必须能被该主体_load_agent读取，保持预发布白名单授权。
6. 质量回归创建有界子任务并持久化关联，报告重核来源、同Agent/版本、冻结数据集修订/摘要、执行快照、评分策略和当前拥有者授权；UNKNOWN/未完成不产生合格报告。0%候选白名单被撤销时报告也不可继续当发布资格。
7. 发布页使用quality:报告ID只读重算，再显式0→正比例。Console quality_gate核对Runtime管理摘要与当前config digest，Runtime再次check_release；不能只拿前端绿色或开发flag发布。quality common摘要有意不包含rollout/eval bookkeeping，因此0%评测后放量不因百分比改变让内容证据自失效。

## UI可操作性与仍须现场验证的部分

现有组件具有各关键API动作，但尚不能据源码宣称用户主线验收完成。QualityWorkbench提供Run ID/最后序号、预览/固化、数据集创建/冻结、候选版本/配置指纹、回归、状态恢复和报告；配置指纹可从发布结构检查/只读预检取得，Run ID/末序号可从工作台或Run页取得。各入口分散且需手工复制精确标识，需主agent现场确认导航、身份一致、选择版本和摘要取值是否可自然完成，而不能测试脚本替用户从API提取后填入。

formal发布工作区文案先要求“从评测中心取得quality引用”，没有在同一主流程解释第一版先0%白名单预发布、随后正式Run取样的顺序；质量中心又要求已有正式Run和0%候选。即便后端无循环，用户会感知循环。建议加入受控向导/明确下一步链接，保留真实显式动作和当前服务端核验，不自动执行/发布。需引导到正式工作台而非把草稿回执升级为质量证据。

当前formal规则仅model-free-public-exact-text；带知识、工具、Skill或真实模型的通用业务Agent不能沿此链获得正式合格报告。这是已有能力边界，不可用本批UI向导伪称已支持。完整业务正式评测需要新增受支持且有来源证明的评测策略；本轮可先验收明确受限的真实持久化本地无模型主线，保留通用业务缺口。

## 测试是否替用户补步

services/runtime/tests/test_r2_quality_integration.py的真实链fixture通过管理API创建Agent、0%+human:alice发布；build_chain再直接POST /v1/messages生成来源，GET Run读取末序号，随后逐个API固化/建集/冻结/回归/取报告。它证明后端允许安全bootstrap及拒绝无报告放量，但不是产品UI完成了这些步骤。

services/runtime/tests/test_r2_quality_capture.py直接DB创建AgentVersion、Run、RunInput与带quality_source事件，是捕获权限/来源边界单元夹具，不可当首次真实创建来源Run证据。datasets/regression/report单元测试的DB夹具同理。

apps/console-web/tests/browser/r2-quality-console.test.mjs主要拦截console请求返回fixture，覆盖发布未知状态/旧身份迟到结构检查；并不从空的新Agent在真实后端走完质量主线。当前脚本级集成不能替代“用户仅用UI从新建→预发布→来源Run→报告→放量”的单条验收。

建议主agent优先现场验证并修上述最小按钮阻断，然后新增一条全真实本地UI关键路径：空隔离租户创建Agent、0%预发布、终端用户运行并只从UI取ID/seq、固化冻结、从UI选候选/取得摘要、回归取报告、正式放量。浏览器仅驱动操作，不以API/DB补业务步骤；真实后端拒绝的分支保留日志。成功范围限定本地支持策略，绝不以seed业务链、mock通过或付费/生产接入代替。


## 阶段2：C/D/E/F实施后的独立源级复核

此阶段只读新产品源码，新增H独立浏览器负例，不开服务/浏览器或全仓测试。主agent已实际捕获baseline-ui.json确认首轮0%按钮问题；C已修复按钮禁用与requiresReleaseEvidence一致。本次已读release-handoff/AgentLifecycle接线：URL quality_ref只在query agent/version与当前选中版本完全一致时填入一次，不自动重算、不自动发布，也不把引用存在视作passed。更换/应用身份仍清旧状态。0%白名单允许受控首次预发布，正比例仍沿正式证据核验；安全要求不因导航参数改变。

D run-quality-handoff要求当前ready、精确selectedRun ID、completed、safe last_seq<=1000、事件数与last_seq一致且seq从1连续、每条同Run、首事件run.created的Agent/版本匹配。Chat另要求当前验签主体与Run主体一致、已应用Token且无authorizationLost/忙/未知写，Runs有独立读取epoch及unknown门控。改输入、重应用身份/撤权或不完整事件不能保留当前交接资格。链接仅传run/agent/version/seq，不传Token或业务正文，接收页须再读取并capture政策核验。此入口不代替来源资格，不据导航链接宣称已固化。

E QualityWorkbench apply/clear保留opaque pending，跨身份隐藏旧request ID但仍锁新写；读取原回执始终使用当前Token，404恢复读不当无效果，路由更新/离开在未决或忙时拒绝。loadSource读取服务器Run并重置旧preview/report/digest，严格校验Run ID及completed/末序号；loadCandidate严格核对服务器agent/version与摘要格式，并在返回后再次核验当前选择与generation。身份变化清scope、abort旧读；迟到响应在fetch/json后均有generation门控。候选摘要不是质量通过，手填摘要也由regression服务端复核。报告回交要求当前冻结数据集、Agent/候选/摘要/回归完整匹配且publish_eligible才显示链接。

F新增/v1/quality/agents/{agent}/versions/{version}/context仅返回当前主体授权的精确版本status、配置/执行摘要与rollout百分比，无prompt/config/工具或业务正文；current_principal与common.human/authorize_agent仍在服务端执行，URL不会授权。候选摘要读取可显示草稿/退役状态不代表能够执行回归；回归仍依赖messages._load_agent已发布/0%白名单与真实冻结证据。正式capture来源依然由quality_capture校验本人、完整事件、指纹和公开无辅助上下文政策，没有把UI已完成Run摘要当作来源真实性证明。

本阶段未确认新增P0或未知写锁丢失路径。需要保留两点验收边界：普通管理员可以读取他人Run元信息不代表可capture（服务端仍本人限定）；跨身份原pending成功回执只能由当前服务端实际获准读取后结束，不能仅按Token文字猜同一人。

新增apps/console-web/tests/browser/r2-mainline-h.test.mjs 1项独立负例，node --check通过：恶意URL只填提示、不自动fetch或写；旧身份source请求故意迟到，在应用新身份后不得回写旧Agent/版本或出现报告回交入口；所有调用不得有变更写。测试使用局部HTTP契约夹具，待主agent集中执行，不能冒充全真实主线通过。现有99项API/契约、作者handoff初验与B正在编写的双版本/审批真实UI链分开记录，最终全UI尚未通过，不据本次读源提前关闭主线验收。


## 最终真实UI证据独立核对（质量主线已通过，审批另计）

H实际阅读apps/console-web/tests/browser/r2-mainline-ui.test.mjs完整脚本、support.apply辅助、mainline-quality-ui.json阶段与wire字段，并核对mainline-ui-third.log。日志明确质量主线单项通过，耗时约72秒；质量JSON最后阶段PASSED。该日志整体仍是pass1/cancelled1，审批分支当轮超时，不能把文件名third或质量PASSED扩写成两个场景全部通过。审批最新集中复验结果由root随后补录，不在本节推定。

质量场景从Date.now生成的新Agent ID开始，全部业务动作由实际页面控件完成：Builder新建保存→独立草稿调试执行/ACK→formal空引用失败→安全0%候选准备/白名单预发布→工作台真实登记/执行/ACK及读取completed→来源读取/末序号→预览/同意capture→数据集创建冻结→从候选信息控件取摘要→回归/报告→quality引用导航返回发布重新重算passed→100%放量。随后通过UI复制新版本2，再次走真实来源/质量回归/100%，选择版本1执行回滚并在审计页查询agent.rollback。该场景关闭了首轮“只有API集成替用户补步、UI主线未证”的有界缺口。

脚本仅从临时身份文件读取签名合成Token填入UI，初始化Console工作身份localStorage；未见page.request、route mock、fetch代办、DB写业务状态或读取HTTP正文后暗填业务ID。support.apply只填Token、点击应用并等待账本可读，不调用旁路业务API。Run ID读取inputValue、配置摘要读取页面表单、报告引用从报告innerText提取，均来自用户可见页面。wire监听只记录method/path/status，实际JSON字段集合也只有这三项；不保存Token或业务响应正文。fixture提供本地签名身份/迁移服务/合成模型与工具能力，与脚本为每个新Agent从UI执行业务步骤分开；该证据不代表真实外部IdP或付费模型。

H通过view_image实际查看本批shots/mainline-v1-released.png和mainline-rollback-audit.png：前者可见真实quality:引用、100灰度、human:alice白名单与发布/调整/回滚入口；画面下方在刷新后显示“尚未读取当前引用的评测证据；发布资格未知”，属于当前缓存清理提示，所以这张局部图本身不能单独证明质量报告通过或发布结果，需联合脚本已等待passed/操作成功、真实200 wire与PASSED阶段。后者可直接看见已读取审计、alice、agent.rollback和该新Agent@1及详情入口，未展开详情，不声称图已验before/after全部正文。这是两张实际桌面viewport图，不是全页/移动端或所有错误态视觉证明。

审批场景另建含ticket.close_batch与user_input的候选，脚本只走0%显式白名单预发布，再由Alice发起、Bob读取已持久影响预演并批准、Alice补充输入，同Run完成且tool.executed数断言为1。它没有为工具候选固化正式质量样本/报告，也没有将工具版本放到100%；因此不能称“工具型Agent正式质量发布已验”。当前formal model-free/public exact-text边界保持，工具审批分支只能作为0%授权候选执行/审批/补充输入回执场景单独计证。root已将输入按界面Schema填为对象声明，最终是否整条通过仍等其集中日志，不把此前schema400当成产品绕过或假通过。

本次仅更新H报告，不修改产品、测试或主线map，不再运行服务/浏览器/全仓。质量双版本真实UI主线可标有界通过；审批终态、全部Console39项与通用真实业务/真实模型质量能力仍按各自实际证据和剩余差距登记。


## 最终私有DB统一复验核对（替代前述审批待验状态）

H再次独立读取mainline-ui-final.log及当前mainline-quality-ui.json、mainline-approval-ui.json：最终日志tests2/pass2/fail0/cancelled0，质量主线约47.5秒，审批主线约2.7秒；两JSON最后阶段均PASSED，wire仍只有method/path/status。质量本轮为新Agent ui-mainline-1793939724339，两个正式来源Run和两个quality报告均不同，随后版本1回滚/审计完成；审批为另一个新Agent ui-approval-1793939771067、同一Run run_d5e81f92d9b94673b17d，阶段包含Alice等待审批、Bob批准、同Run完成且一次工具执行。此前third.log审批cancelled属于保留的失败历史，不是最终状态；刷新后等待heading再判断与按UI Schema填写对象修正的是测试操作/等待，无需借产品改动掩盖超时。

H实际view_image查看最终mainline-approval-completed.png。画面是审批页中段viewport，可见当前主体账本default/human:alice、只读账本与定位原Run控件；没有显示下方completed标题或工具时间线。因此不能以文件名“completed”或这张图单独声称终态/只执行一次视觉证据；该结果以完整UI脚本等待终态及tool.executed计数断言、PASSED阶段和最终日志为依据。最终两张质量/回滚截图路径被新轮复用时，前节所记录旧内容对应当时实际看过的版本，H此次不冒称重新查看了被覆盖的质量/回滚图。

最终可确认的代表范围：本地支持的无模型公开纯文本Agent，从空白新建、草稿独立调试、0%评测预发布、正式来源Run、capture/冻结集/回归报告到双版本100%放量及回滚审计，真实UI有界通过；另有工具型0%白名单候选的真实Run审批/补充输入/同Run终态通过。工具候选未获得formal工具质量报告，未100%正式放量，仍不等于工具质量正式发布或真实业务上线。

业务推进未用page.request/route/fetch/DB代办的脚本审查结论保持；root另行只读诊断GET不记为业务推进步骤或UI通过依据。签名合成身份文件只用于界面填Token，不把读取身份当业务seed。H仅改本报告，未改source/map/test。当前两条代表场景验收可关闭，Console全部39项、通用工具/模型质量策略、生产/付费/真实业务的边界继续保留，由root统一冻结总清单。
