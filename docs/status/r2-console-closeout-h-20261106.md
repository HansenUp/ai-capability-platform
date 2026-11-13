# H独立对抗审查：Console39项收口

日期：2026-11-06。只读审实现；未修改产品、共享CSS或全局验收清单。H仅新增独立测试和本报告/证据规划。作者定向通过及主agent集中结果不冒称H独立执行。

## 当前结论

发现两项需原作者/主agent修复的P1，均已及时报告。F一项身份残留问题已作者修复并经H源级复核，浏览器仍待集中验。D/E其它已列边界未发现同级新增问题，但不能据只读审查证明所有竞态/真实环境安全。

### 1. 审计对象字符串前缀有资源歧义（P1，已独立复现，待主agent修）

Console AgentCreate的agent_id只限制长度，允许`@`。新_visible_audit以assigned Agent ID或`assigned+'@'`前缀匹配审计object，因此alice被分配A、bob持有A@private时，alice能读取object=A@private@1的他人Agent审计；同一谓词保护详情也受影响。这是实际创建API/真实SQLite DB复现，不是只读猜测。

独立用例：`services/console-api/tests/test_console_closeout_h.py::test_agent_id_delimiter_cannot_expand_audit_visibility`；初轮1失败保留`docs/evidence/r2-console-closeout-20261106/h-delimiter-initial.log`。测试覆盖列表、旧列表、精确过滤/游标和详情；主agent修复后才重跑。建议结构化不可歧义resource agent_id/version作为鉴权依据；历史不能可信解析时对普通ADMIN失败关闭，租管仍按tenant读取。不能仅假定agent ID不含@，也不能仅过滤detail而泄露对象存在。

### 2. Run读取身份重应用会清掉未决写锁（P1，源级确认，待D修）

Runs.apply→clear将restoreUnknown/scheduleUnknown和原等待标识全部清空。同一令牌再次应用后，可重新加载仍working的原Run/可恢复最后检查点并再次提交未知restore；这是“读取成功不解锁”修复的另一条绕行。定时等待同样被清。不能以换身份或重新应用身份推断旧操作无效果。

已通知D与主agent。H新增独立浏览器例`H同身份重新应用不能抹掉原Run未知恢复写锁`，在响应丢失后重复应用相同身份，重新读取原Run/working诊断，要求恢复按钮仍禁用且只有一次POST。作者应保留未决等待，同时对不同未验证scope隐藏原Run/计划ID；原主体核验后才能恢复。后端现有幂等/终态/active_scope仍保留，不将前端锁说成分布式安全边界。

### 3. 审批到期等待跨主体残留（P1，F已修，浏览器待集成）

初审Chat.apply清Run/history/verified却保留expiryPending；保留锁正确，但原模板不按scope门控，换身份后仍显示旧Run ID/seq及读取按钮。H报告后F改为expiryReadable要求applied、token模式、ledgerReady、非authorizationLost且verified.scope_id精确匹配；其他身份仅泛化提示，不显示原标识/恢复按钮。401/403/404清旧Run/历史并标authorizationLost，旧ledger记忆仅保未知锁，不渲染私密回执。H已读源复核该门控；F新增第5浏览器例由主agent集中运行，尚不宣称通过。

## D/E/F已审边界

- D：Run实际七状态/十四边与当前最后检查点语义保持；工作中诊断不能结束原未知等待；定时列表缺项/原ID404不解锁；精确回执核ID、Agent、版本、时刻、指纹、动作状态并显式确认。草稿目录/流撤权清旧版本、输出与样例；digest绑定原选择。仍须修上述identity重应用绕行。
- E：无效/重复身份头固定401，不回显值，缺省本机开发行为保留；不冒充正式JWT认证。审计过滤在limit/cursor前，详情无权404；当前归属重验。需修上述delimiter歧义。batch列表复用_batch；执行回调409/未知保claim，仅已确认拒绝不宣称远端回滚。
- F：队列/历史读取统一RuntimeRequestError，权限失败清旧内容；Usage仅完整连续事件、有限非负safe integer；Run刷新绑定请求时ID；过期写先锁，恢复必须同主体、同Run、后续精确指纹拒绝事件与APPROVAL_WAIT_EXPIRED，不凭队列缺项解除。最终视觉/键盘仍待集中验。

## 独立浏览器与39项证据规划

新增`apps/console-web/tests/browser/r2-console-closeout-h.test.mjs`：8模块入口各一项，覆盖拒绝/未核验态、错误响应原文不回显、1440/390无页面横溢、skip-link键盘跳主内容；可由CONSOLE_CLOSEOUT_SHOTS输出16张截图。另1项覆盖D同身份重应用未知锁。只完成Node语法检查，H未启动服务或浏览器。

模块smoke只是39项共享页面层证据，不能代替各子视图正常/拒绝/超时/未知及完整功能验收。39项逐条计划见`r2-console-closeout-h-evidence-20261106.json`，全部H浏览器与最终视觉均NOT_RUN，由主agent集中结果回填总清单。H未view_image当前截图，因此本报告不以截图宣称视觉已验。

保留完整组织树/正式IdP、精确provider成本/媒体、任意native checkpoint、共享数据集治理/通用DLP与语义红线、生产留存调度等功能差异；不把八任务交付或module smoke升级为39项/R2完成。

## 主agent修复方案与后续验证交接

主agent已接受审计分隔符漏洞，拟将所有Agent审计写入服务端保留的结构化资源标记，按真实agent_id精确匹配当前归属；旧无标记审计对ADMIN失败关闭，不猜object分隔符。H复核已知_audit调用源未见外部可直接写同shape顶层保留标记；仍应在helper删除调用者同名保留键并只由显式agent_id参数重建。实现归主agent，不冒称H已修。

独立后端文件已扩成3项：分隔符隔离、含@本人授权正常、旧无标记ADMIN拒绝且租管可读。初轮只运行第一项且为红；新增2项尚待主agent修复后集中或召回H重跑。Ruff/format及浏览器Node语法检查已过。D同身份重应用绕行已发原作者；H报告在本阶段仍将其标待修，而不凭口头方案关闭。

## 审计结构化资源修复的独立复验

主agent已实际落地服务器保留_resource标记：helper先删除调用detail同名键，仅显式agent_id参数生成protocol/kind/raw agent_id；8个Agent/permission写调用已传入。列表/search/详情以JSON字段与当前归属精确匹配，不再解析object。历史无标记仅租管可见，不猜测回填。H已读源复核这些路径。

H独立重跑自己的3条真实DB用例：3 passed、1既有Starlette warning、0失败，日志h-delimiter-final.log；初轮1失败日志仍保留。分隔符隔离、含@本人授权正常、历史ADMIN拒绝且租管可核均已实测闭合；不替代MySQL/正式IdP验收。

另发共享skip-link兼容风险：App router-view以route.fullPath作key，新href=#console-main可能hash导航重建页面并抹掉读取身份/未决内存状态。H补第10项浏览器用例“键盘跳到主内容不重建Run页或抹掉读取身份”，主agent集中验证后裁决/修复；H此时尚未运行浏览器，不冒称已复现。

共享skip-link主agent已改@click.prevent，只focus+scroll main，不改变URL/router key，保留href fallback。H补第11项未保存Builder草稿跳主内容不清空、不POST保存，与第10项Run读取身份保留共同验证。当前H文件总11项，全部浏览器仍待主agent集中执行。

## D身份重应用修复的源级复核

H已读Runs最新实现：clear/apply不再清除restoreUnknown/scheduleUnknown及原wait；只清读取数据、预览和可见标记。原Run精确inspector成功后才恢复原Run标识；原schedule精确GET并matchesScheduleScope后才恢复原登记标识，终结按钮也要求visible。恢复、定时登记/执行/observe/ack入口以两类unknown同时阻止，避免新操作覆盖原未决写。迟到读取仍受generation/assertCurrent约束。本次只做源级复核，不重复作者30项定向测试，也未运行浏览器。

额外发现write非OK分支未像request一样在401/403/404清读取数据，可能写时撤权仍留旧轨迹与原wait可见；已发D和主agent，要求仅清read data/visible而保留unknown/wait。该小项待作者落地后补记。浏览器总11项仍由主agent统一执行；39项及最终视觉状态不因此升级。

D随后已补write的401/403/404分支：clearReadData隐藏旧轨迹和原wait标识、清表单/凭据并撤销applied，但保留unknown和原wait。H再次读取该分支确认源级修复；本项关闭源级发现，浏览器撤权回归仍归主agent集中验收。

## 最终截图独立查看（21张，浏览器结果仍待主agent）

H通过view_image实际逐张查看八模块h-{agents,builder,debug,release,runs,approval,tenant,audit}-{1440,390}.png共16张，另查看approval-closeout-1440/390、run-console-diagnostic、tenant-390、audit-390共5张。完整实际查看路径已写H evidence JSON。以下只依据画面，不以源码代替视觉验收。

- 八模块入口图：Agent/Builder明确显示未获读取权限；Release显示HTTP403且未保留版本；Tenant/Audit显示当前角色无权限；Debug/Run/Approval显示尚未核验/应用身份。这是拒绝或未核验态布局证据，不是正常填充、加载成功或操作成功。1440页面主次区域清楚；390px表单堆叠、按钮与提示可辨，未见主内容被页面边界截断。顶层导航在390px仅显示局部，不据静态图证明横向滚动或键盘可达。
- D：Debug双栏在390px改为单栏，未核验提示与禁用入口清楚；Run身份、筛选与定时表单单列可读。run-console-diagnostic是桌面中段局部图，只可确认失败恢复说明、只读诊断按钮与上下文估算表清楚分组，并明确362 Token为估算、Mock非付费用量；未覆盖完整事件表、检查点恢复/未知锁或正常完成Run。
- F：审批入口的身份→账本→审批→本人确认步骤与未读取提示清楚，390px卡片不互相重叠。approval-closeout-1440显示已填充的合成审批卡、参数、截止时间、预览批准/拒绝以及未知Token/未提供计量；390图是滚动中段，只显示来源覆盖范围、未知费用/预算、失败恢复，未展示移动审批卡全貌。不能把它认定为整页390正常审批验收，也不证明到期收口已执行。
- G：tenant-390显示已授权TENANT_ADMIN、合成租户名称/说明、配额、成员与分组；audit-390显示已读取审计的一行时间/操作者/动作。表格被限制在局部区域，Tenant操作右侧与Audit对象/详情未在同屏完整展示；静态图不能证明能横向滚动到全部操作，交互由主agent测试补证。截图中的PRIVATE-*是已授权合成fixture内容，不据此指控泄漏；拒绝态对应图没有显示这些旧内容。

本轮未发现可单凭这些画面确认的阻断视觉缺陷。可关闭“没有任何独立看图”的证据缺口，但39项具体子视图的最终视觉仍未全验，状态统一记ENTRY_DENIED_OR_UNVERIFIED_INSPECTED_FINAL_SUBVIEW_NOT_RUN；保留全部功能差距与overall_requirement_complete=false。截图生成不等于浏览器11项通过，主agent本轮执行结果尚未写入，C测试标题定位器修正也不计作产品缺陷。

## 冻结前全页补图复核

H实际再次view_image查看d-runs-diagnostic-unknown-1440/390、d-draft-loaded-output-1440/390，以及被覆盖更新的approval-closeout-1440/390。D新增4个唯一路径，合计实际看过25个唯一路径（审批2路径已看新版）。这仍是合成HTTP契约状态，不是生产联调/实际业务成功。

Run全页明确显示working原Run、恢复结果尚未确认、不能再次提交和禁用恢复/新定时写；390px提示未被裁掉。状态图右半及事件列依赖局部横滚，不能说同屏全部可见；检查点恢复按钮窄列逐字换行是可用性小项，当前已禁用状态不构成能重复恢复的证据。Draft全页可看到已核验身份、只读恢复的COMMITTED合成输出、debug标识、长hash；390px长hash换行、输出完整可见，原登记ID输入框只显示前段但不撑开页面。草稿目录为空，因此不能认定正常已选草稿执行流程已验。

审批1440新版全页展示账本、Run、未知指标、审批参数、到期/预览操作与工具时间线；但approval-closeout-390新版图像反复拼接同一页顶品牌/导航/hero/身份开头，未出现下部审批卡。这是当前截图证据异常，已即时通知主agent，暂不能作为移动端全页审批验收证据；不从截图捕获异常推定产品失败。待重新捕获后再冻结该证据。H两文件仅更新视觉边界，不写入仍在主agent运行的组合测试通过数，也不把夹具复用残留计为产品/权限失败。

## H最终冻结交接

主agent改为明确的region截图并保留坏图approval-fullpage-capture-invalid-390.png供追溯；坏图不作为验收证据。H实际view_image复看approval-card-closeout-1440/390与替换后的approval-closeout-390 viewport，新增2个唯一已看路径，合计27个唯一路径。两个卡片region均完整展示工具名、调用标识/参数hash、合成参数、未知影响、截止/0秒及服务端最终复核、显式超时核对与批准/拒绝预览按钮；390px长hash换行，按钮与参数未被边缘裁切。移动卡片可见性证据缺口已闭合，无需继续等待重截图。viewport仍只是结果摘要局部，不冒称整页通过。

H冻结结果：独立审计后端3项实跑通过；源级发现已由作者修复并复核；八模块拒绝/未核验入口和D/F有界合成HTTP状态截图实际查看；未发现这些有效截图可确认的阻断视觉问题。39项功能差距、未查看子视图及生产验收边界不变，overall_requirement_complete仍false。最终组合测试总数/新私有DB重跑结论由主agent回填，H不等待也不推定通过。


主agent集中回填：新私有数据库最终22文件109用例全部通过（browser-final.log），其中H11条为入口/拒绝/焦点及独立负例，不能等同39项子视图全功能通过。Console633、Console/Portal/Desktop单元660（Desktop53，Console+Portal607）通过；保留作者视觉边界和16/23口径。
