# R2执行约束：Agent并发专项

2026-11-06。本地合成开发；未接真实业务、付费模型或生产。总路线R0–R9不变，本报告不代表R2全量完成。

## 契约与实现

`config.execution_limits.max_concurrent_runs`为1–1000严格整数，bool/字符串/小数/未知键拒绝；移除配置保留旧无限默认。Runtime与Console复用`ai_contract.execution_limits`验证。

准入按tenant_id＋agent_id跨版本执行，所有创建路径统一经过persist_run内同事务admit_run。数据库guard行写锁串行化准入，再读取真实非终态Run与各Run冻结并发策略，和请求限制取最小值；未配置的新请求也不能绕过既有活跃限制。没有进程semaphore，也没有独立计数器漂移。

submitted/working/input-required/auth-required均占槽；审批/输入挂起保留槽，前端应明确提示可等待/完成/取消释放。租约过期不释放槽，另一worker恢复同一Run不重复占槽；completed/failed/canceled状态提交后释放。拒绝或创建事务回滚不会留下Run/策略。跨tenant或Agent独立。已有历史快照不改写。

HTTP409返回code=AGENT_CONCURRENCY_LIMIT和constraint中的limit/active，未创建Run；配置错误422。迁移和共享接线由主agent实施：Runtime0018，guard/policy表及查询索引。SQLite/MySQL实现，其他数据库dialect失败关闭；本批实际仅验证SQLite，未声称MySQL外部环境已验。

## 证据

- 原型关联：console.builder资源/高级配置与console.debug运行反馈；主agent按181条清单最终映射，不新增“已完整通过”行。
- 新增源码：`services/runtime/src/runtime/execution/concurrency.py`、`packages/contract/src/ai_contract/execution_limits.py`。
- 专项：`services/runtime/tests/test_r2_agent_concurrency.py`，22通过。
- 真数据库竞争：16个同时开始的独立session/连接，限制3时恰好3成功、13拒绝，无超配；策略/Run数量一致。
- 实际事件终态：EventLog.transition completed/failed/canceled及事务回滚；实际API双入口/v1/runs与/v1/messages拒绝，无部分Run残留，取消后下一请求成功。
- 其余：四类非终态、过期租约/接管幂等、多版本有限/无限混用、租户/Agent隔离、创建回滚、严格配置边界。
- 定向日志：`docs/evidence/r2-execution-20261106/concurrency-targeted.log`。生产两模块mypy通过，新增源码与测试Ruff通过；组合回归及浏览器由主agent集中记录。

首次API测试失败为测试仍断言旧detail对象，而已集成HTTP错误信封使用code/constraint；实现已返回409，修正断言后22通过。未以更改服务端限制绕过测试。

## 独立审查

另审查严格Schema的共享语法与Runtime guard_turn：完整轮次缓冲后验证，失败无Text/Thinking泄漏，工具轮不套最终Schema但丢弃解释Text，原生自管循环拒绝。发现工具轮缺失Usage未拒绝，已通知作者，作者确认改为所有严格轮次恰一次Usage并补测试；最终验证由作者与主agent完成。

## 限制

挂起计入并发是本批明确的安全边界，不能将“等待审批/输入”显示为已释放容量。未提供自动抢占、优先级队列或动态修改在途Run策略；无限旧Run仍计入配置请求的活跃总量。不存在生产部署或真实MySQL负载承诺。


## 产品回执接线复核与修复

独立集成检查发现工作台此前仅将ValueError等转为确定拒绝，新并发异常继承RuntimeError会返回409但attempt仍PREPARED。现仅捕获明确的ConcurrencyLimitExceeded（不吞一般RuntimeError），在创建savepoint回滚后记录`REJECTED_NO_EFFECT`＋`rejection=AGENT_CONCURRENCY_LIMIT`，保留主体锁直到本人显式ACK；工作台与隔离A2A两入口一致。其他RuntimeError仍保留未知/原事务回滚语义，既有故障注入测试未放宽。

新增实际HTTP：先prepare→另一用户占满→execute确定拒绝→GET恢复同回执→Run/Input/Credential/Policy/Event均不存在→未ACK不可新建、他人/旧revision不可ACK→本人ACK→取消竞争Run→新建成功。两入口及历史创建回执回归`41 passed`，日志`concurrency-workbench-a2a.log`。

隔离合成评测的persist_run逐子项调用另有持久父批次，不能把已完成子项说成全批无副作用。对本次已知并发拒绝新增最小退出语义：

- 首子项准入被拒绝且无Child，记录REJECTED_NO_EFFECT、拒绝Run引用；ACK重新核验无Child与该Run全套证据不存在。
- 已有完成前缀时记录STOPPED_PARTIAL。回执result包含rejection/rejected_case_id/rejected_run_id/completed_case_ids/children_digest；保留已完成子项，不生成分数或发布资格，不自动重跑；ACK重验已完成前缀精确版本/主体/租户/终态/事件digest与拒绝Run不存在后解锁。
- 任意未知异常/真正进程中断仍留EXECUTING，禁止重复execute续跑或伪造无副作用。

该变化仅复用隔离合成评测回执，不启动正式Run质量链⑤。STOPPED_PARTIAL加入隔离history状态过滤；正常Runtime不挂该router，不声称正式生产评测已实现。

新增HTTP首case与第二case实际跨版本竞争，覆盖只读恢复、不重跑、他人/旧revision ACK拒绝、伪造冲突Run与子项digest篡改拒绝、本人ACK与下一批成功；原评测/比较/规则回归`108 passed`，日志`concurrency-evaluation-final.log`。最初2项测试失败来自fixture企图增加原本禁止的精确config及0%版本缺少白名单；改为另一已发布有限版本＋本人白名单真实占用同Agent容量，不降低隔离准入要求，失败日志保留。

isolated_evaluations和isolated_a2a两个生产模块mypy通过，相关源码/测试Ruff与diff检查通过。workbench显式mypy仍有既有三处Any返回错误（123/186/202），不声称全仓mypy通过。
