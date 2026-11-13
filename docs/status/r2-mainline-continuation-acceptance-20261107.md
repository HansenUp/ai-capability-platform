# R2主线恢复出口：五任务统一集成验收（2026-11-07）

结果：PASS_LOCAL_SYNTHETIC_TARGETED。五个子Agent三槽滚动，A剩余主线/通用取消、B Runtime、C共享对账、D两草稿页、E独立审查；父负责契约协调、真实恢复夹具、集中回归、固定候选与全局收口。两处当前产品阻断已消除；R2整体未完成。

## 先梳理的阻断与交付出口

A覆盖Console全部39项并分类本地必须补、已有能力的有界差异和外部依赖，详见[r2-mainline-continuation-a-20261107.md](r2-mainline-continuation-a-20261107.md)。本批选择两个实际可达性阻断，不重复上一批CAS，也不靠新增模型/算法替代用户闭环。

|主线|实施前阻断|当前交付及实际出口|
|---|---|---|
|四步草稿保存→继续编辑|响应丢失后只判断版本存在；uncertain锁无法原页精确核对收口|冻结原请求/主体/目标，完整内容与严格revision只读对账，展示匹配/差异/不可核验；显式确认前再读，采用新CAS基线，原请求不重投，后续编辑保留dirty；再保存真实成功|
|高级草稿保存→继续编辑|未知保存ACK没有更新editRevision，下一次保存冲突|同一共享对账合同；ACK前新读取，更新实际revision及原提交baseline，当前编辑不冒充已保存；纯草稿409确定拒绝，跨服务发布409仍按未知核对|
|实际质量回归→取消/恢复|取消入口整体受write rows条件限制；空child/交互回归不可取消，而后台阻止新回归|通用取消与写审批卡分离；UNKNOWN/EXECUTING/CANCEL_REQUESTED及STOPPED_PARTIAL可显式请求取消；只读核对真实结果，未自动创建新回归或授质量资格|
|取消→新回归准入|丢失Run被当未执行，或Run已canceled掩盖unknown operation；预检查后新operation未被考虑|仅无操作的RESERVED/noRun可确定未派发；其他missing保持CANCEL_REQUESTED。最终收口事务重查全部child operation，仅executed/failed为终结，其余含retry保留未知；有终结操作保守STOPPED_PARTIAL，新回归继续被未知父阻断|

共享合同为draft-save-recovery.ts；无新增数据库、后端草稿接口、发布或审批状态机。旧省略CAS/无revision响应、读回缺失/撤权/不匹配/已发布继续保留未知锁，不以“版本存在”证明写入成功或exactly-once。精确读回匹配只证明当前状态；确认后的后续保存仍由服务端CAS保护。

## 集中验收

|检查|最终结果|证据（相对本批evidence目录）|
|---|---|---|
|本批及主线页面组合|23/23，7条真实业务UI＋3条合成中断夹具上的真实恢复UI＋13条HTTP契约|ui-final.log|
|真实草稿响应故障|两个入口均实际POST提交后仅丢弃响应，核对/显式ACK/第二保存成功；只出现两次不同保存，无原请求重投|ui-final.log中的2条恢复场景|
|真实回归恢复UI|empty及RESERVED/noRun取消为CANCELLED；已派发但缺账本保持CANCEL_REQUESTED，未授发布资格|recovery-ui/cancel-*.json与PNG|
|旧原型/组件兼容|40/40，含真实旧flag发布/审批、草稿未知锁及隔离数据集恢复|legacy-profile-valid.log|
|Runtime组合|56 passed，1既有Starlette/AnyIO弃用warning|runtime-targeted.log|
|前端定向|49 passed，含共享合同18项独审组合与旧生命周期/质量/资源测试|web-targeted.log|
|固定候选|84 passed，1既有warning；来源逃逸0，冻结后源码漂移0，双服务冷启动与SDK/Console/Portal类型和构建通过|candidate-reproduction.json、candidate-logs/|
|静态|Ruff、UTF8/NUL/AST、vue-tsc与git diff --check通过；181编号保持|ruff-final.log、source-scan.json、types.log|
|清理|两套主线fixture六端口关闭、令牌/私有DB及元数据删除；旧profile运行器自证服务/令牌/缓存清理；候选临时目录删除|cleanup.json、legacy-profile-valid.log、candidate-reproduction.json|

本批evidence目录为docs/evidence/r2-mainline-continuation-20261107。测试有重叠，不相加为整体覆盖率；固定候选只跑本批相关与既有质量/CAS测试，不冒称历史完整核心套件。模型/真实provider未扩展；4既有本地模型保持，未提交推送。

中断账本是seed-recovery-fixture.py显式初始化的合成故障状态，随后全部读取/取消由实际页面及真实Runtime完成；不将初始化当作用户业务创建、固化或回归执行证据。正常创建到发布、回滚及审批另由原主线UI验证。

## 独审、初次失败与修复

E独立复现unknown操作被Run canceled掩盖，以及预读后、实际取消前新增unknown operation被旧结果遗漏。B修后独立3例与B/旧取消合计19通过；最终Runtime56组合和固定候选84再验，初次时序失败保留independent-cancel-race-initial.log。没有放宽来源/审批/阈值或自动重投。

E首次页面测试仅导航按钮空白定位错误，修为可读步骤名后最终两例通过，确认ACK前内容变化会保留锁与输入。旧原型先误放到formal profile，开发闸门缺失导致两例失败；切回原profile后发现原独立management.html一直缺少路由注入（上一固定候选亦如此），父补入内存路由，仅改测试夹具。旧F11真实数据集用例还依赖--no-migrations profile初始化的隔离合成账本，按原支持参数运行后完整40/40通过。所有初次日志保留，不通过降低生产校验或跳过断言修复。最终源码候选在夹具修复后重新冻结/测试/构建；此前候选保留pre-fixture-fix-前缀。

## 剩余范围和下一步

本批两个本地恢复阻断已消除。差异、撤权、缺账本或非终结操作仍明确拒绝解除未知，不代表这些异常已被自动恢复。取消检查证明当前账本读时点与既有合成执行协议，不证明任意外部provider物理停止、零迟到副作用或分布式全局静止。

Console39仍16有界/23部分，181编号不变。下一步依A的39项分类继续细化R2本地准出：本地可补的剩余操作/原型差异与其跨身份、窄屏、失败验收分开登记；受控多轮/多工具组合先明确独立来源/新审批/恢复合同；一般语义/golden及真实provider/native、生产组织/连接器/异节点工件/计费留存保留。外部依赖不得混入本地已完成结论，也不阻止可独立完成的本地主线工作。

内置对话Builder仍按第25节在R2基础主线收口后从B0开始，未启动功能实现；R3–R9仍路线，不因本批自动扩展。
