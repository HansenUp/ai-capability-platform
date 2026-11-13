# R2主线A审计：产品连续链路基线

依据最新AGENTS最高优先级、implementation-plan第14节、全局状态和真实路由/测试源码进行定向只读核对。本批未启动服务、未跑浏览器或全仓，不把上一批129绿及16有界/23部分当本链路通过。场景固定为同一个新Agent、同一签名owner、公有纯文本、无模型Mock、无工具/Skill/挂载。

## P0与依赖纠正

不存在已证实的“formal首次发布必须先质量报告”的后端死锁：Console main.publish仅canary_percent>0才检查质量；0%必须非空评测白名单，Runtime有对应预发布能力。先前快速消息中的鸡蛋判断已撤回。实际待验的是用户能否在页面发现并完成安全0%预发布、正确白名单身份、正式来源Run和回归，再formal放量。不能把默认100%或测试API预发布误判为后端缺能力。

最高优先级是产品引导与可信数据交接：草稿私有样例不是正式quality capture；后者拒绝isolated-evaluation，要求completed、完整事件、public、model-free、无工具等。QualityWorkbench目前要求手填来源Run ID/末seq、候选版本/配置digest，页面间缺少带可信上下文的连续交接。已有结构检查可显示digest，但让用户跨页人工抄写不是当前目标的完整产品出口。

| 顺序 | 页面/操作 | 实际能力与测试代办 | 最小完成出口 |
|---|---|---|---|
| 1 | /manage/builder：创建配置 | 可保存真实草稿；人设、mock harness、无工具/Skill/挂载、公有纯文本条件须明确。 Builder现有browser多为HTTP契约；core-flow用seed(page)直接POST /console/agents，未走创建页面。 | P0：提供可发现无模型纯文本场景配置，保存后携带Agent/version进入草稿试跑与预发布。 |
| 2 | /manage/draft-debug?agent=…&version=…：草稿调试 | 可真实登记/执行隔离Mock、读事件、本人ACK、固化私有调试样例。 r2-core-flow真实UI覆盖，但起始草稿API建立；私有样例非正式质量capture。 | P0：明确该样例不能充当正式来源，提供下一步0%预发布入口，不能放宽质量来源校验。 |
| 3 | /manage/releases?agent=…&version=…：0%评测预发布 | 既有后端允许0%且非空评测allowlist绕过对外放量质量闸门；前端可配置比例/白名单，技术首版鸡蛋不成立。 backend integration直接/admin预发布；core生命周期用开发flag+100%，不是formal0%连续用户链。 | P0：实际浏览器确认formal下0%+human主体白名单可达，文案引导且不误称正式放量；不新增门禁绕过。 |
| 4 | /manage/debug 或 /chat：正式质量来源Run | 已发布版本可从工作台启动正式Run，Run页可读真实事件；正式quality来源仅completed/public/model-free/纯文本无工具及完整事件。 quality integration用client POST /v1/runs构造；审批core另用s12-workbench API创建，不是同Agent纯文本路径。 | P0：同主体白名单创建并等终态，携带run_id+真实last_seq进入评测；隔离Run拒绝仍保留。 |
| 5 | /manage/evaluations → QualityWorkbench：脱敏固化/冻结 | 页面已有预览、显式同意capture、私有dataset创建/读取/冻结和未知写读回。 r2-quality-chain-ui以route.fulfill伪造全部quality响应，手填run_id/last_seq；不能证明真实来源接受。 | P0：Run详情提供质量入口及授权重验；自动读取末seq而非让人猜；所有副作用保留显式同意。 |
| 6 | /manage/evaluations：候选回归 | 已有显式执行与报告读取；真实回归固定数据集/配置快照、exact-text子Run和固定分母。 UI测试手填版本和64位digest，mock报告；integration API构造真实digest后执行。 | P0：通过授权保存版本选择读取权威digest；防跨Agent/版本/数据集，候选变化清旧同意与报告。 |
| 7 | /manage/releases：formal发布/灰度 | 可读取formal评测、显式publish/canary，>0重新核验质量引用；0%桥与放量不同。 现有真实core发布是developmentPass；quality-console多HTTP mock；未见同Agent从真实report到formal放量全UI证据。 | P0：报告携quality引用+Agent/version到发布页，重新读取而非信任路由；发布失败/UNKNOWN不重放。 |
| 8 | /manage/runs /manage/approvals：运行与审批分支 | 真实Run读取、本人授权审批/收口能力已存在。无工具纯文本主线不会自然产生审批，应独立同业务场景工具版本分支。 core审批用s12不同Agent且API建Run；不能算纯文本Agent连续主线。 | P1：保持同Run跳转与身份重验；额外合成审批分支明确记录Agent/version/Run，勿给纯文本增加不兼容工具。 |
| 9 | /manage/audit /manage/releases：审计与回滚 | 已有审计详情安全前后值与版本回滚；回滚需有效历史目标，单版本无法证明。 现存局部测试不构成同Agent双版本formal质量、发布、回滚证据。 | P1：第二个真实版本重复回归/放量后回滚旧可用版本；审计定位准确资源，撤权与未知结果先读回。 |

## 最小依赖任务建议

先由主agent真实浏览器以全新Agent走到第一个阻断，记录页面、实际HTTP与错误；作者按依赖修复，不按23项零散队列。产品任务至少覆盖配置/0%评测引导、正式Run→质量来源交接、授权候选版本与digest选择、报告→formal发布交接；其后验证同Agent双版本回滚与明确审批分支。共享路由/契约只由主agent接线，各作者唯一文件边界。

八角色可分为：A链路映射/后独审；B创建与0%预发布引导；C正式Run与来源handoff；D固化/冻结操作链；E可信候选与回归；F报告到formal发布/灰度；G治理收尾/回滚/审批分支；H独立真实浏览器和失败对抗。三个子槽按前置依赖滚动，审批分支不阻塞纯文本质量主线，但必须单列验收。具体文件所有权由主agent统一确认，A不派子agent。

安全边界：不放宽捕获策略、formal质量闸门、授权、UNKNOWN禁重放；route携带ID仅作提示，读取后端重新核验Agent/版本/owner/digest。对每个请求保留未知写的原request读回出口，撤权清私密旧结果。真实provider、语义评分、IdP和生产不属于本地纯文本主线必需前置。

证据核心：r2-core-flow.test.mjs真实局部UI但API创建Agent和审批Run、开发flag发布；r2-quality-chain-ui.test.mjs为HTTP mock且手填digest；test_r2_quality_integration.py为真实后端API链但直接/admin0%预发布。因此它们互补证明契约，尚未证明一个普通用户在页面连续走通。最终需一次新场景全UI业务操作、真实API后端结果与固定候选重现，夹具仅初始化身份/服务，不代办创建、预发布、质量或放量。

## A召回独审：入口G/C与主线交接

已读本批八角色计划及B/C/D/E/F/G作者报告，定向复核G三页面与draft-entry-flow、C生命周期与release-handoff及B fixture profile。实际查看baseline-prepublish-block.png：0%与human:alice白名单可见，检查并发布按钮处于禁用，附近仍显示旧blocked结果。该图支持真实页面阻断，不支持后端预发布死锁；当前修复后完整UI尚未通过，不能标完成。

C将按钮禁用条件复用requiresReleaseEvidence，0%不再被旧失败证据错误禁用；prepare仍要求0%非空白名单，正比例仍要求实际质量重验。新0%准备按钮只清旧引用与修改本地表单，无自动写。quality_ref仅规范UUID且精确Agent/版本时接纳为一次未核验提示；切身份消费提示，重新选中清旧评测，不把URL当资格。未见新增阻断级源码问题。

G的Builder入口要求已保存同版本、当前身份scope相同、无dirty/busy/UNKNOWN；草稿调试出口还绑定真实快照与当前Agent/version，原回执须本人收口。未调试时允许只读核对快照进入候选，但没有宣称已执行；未决/UNKNOWN/其他工作台锁不被导航解除，同页query和离开守卫保留恢复上下文。预检页仅传资源标识。明确私样不是formal来源，没有将私样自动转成正式质量用例。未见新增阻断级源码问题。

D/E/F交付按依赖接入9步map：实际正式Run及完整序号→显式来源读取→capture/冻结→当前签名主体授权候选context→回归报告→绑定版本返回发布。D/E/F细节依据作者报告及交接契约记录，不冒称本轮A逐行独审所有文件；F的11+既有88共99通过仅注明主agent报告。身份、版本、digest、数据集绑定仍由真实服务端复核。

B fixture的--r2-mainline仅允许serve/browser-info/r2-next及真实迁移；1条/100%阈值仅可销毁profile，现有初始化种子先完成，ready前切formal门禁，未把种子当本次业务Agent。检查时B的r2-mainline-ui.test.mjs尚未落盘，不能审核未完成测试为无API代办或全链通过。B后续必须从页面创建新Agent，网络只读观测不能用page.request/DB/route.fulfill代办业务；双版本formal回归/放量/回滚和独立审批分支都须最终真实运行。

当前主agent报告交接浏览器初验19/20、一项定位器修正后重跑；A不将未终结结果写为通过。map保留SOURCE_REVIEWED_FULL_UI_PENDING，运行治理两步仍未新验。最终fullUI、失败对抗及固定候选结果由主agent统一回填。仅修改A报告和map，未开服务或运行全仓。


主agent最终回填：新私有数据库mainline-ui-final.log真实UI两条2/2通过。同一新Agent双版本formal质量/放量/rollback审计，工具0%独立审批分支同Run收口。无业务API/DB代办；59页面权限异常回归单列。初验标题后缀、路由未等待、错误Schema输入、刷新后立即count导致假超时已保留日志并修测试，不放宽服务端。边界见统一验收，不升级R2全部完成。
