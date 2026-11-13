# R2 Run运行记录产品化（2026-11-05）

## 实现

- `GET /v1/runs/{run_id}/inspector`：复用run_reader，仅完整历史可读主体可读取；同租户与保留profile规则不变。事件最多1000条，部分读取时Token保持未知；不返回提示词/输出等原始payload。返回真实状态路径、事件重放检查点、async/inline模式、创建至终态（含等待）耗时、可核验Token和租约纪元，成本没有可信事件契约时明确未知。
- `POST /v1/runs/{run_id}/restore-checkpoint`：发起人员、当前working、未变化的last_seq和当前最后检查点才可调用；先核对原工作台写锁，再委托现有resume重放，不能回退日志、恢复任意旧序号或重执行历史业务写。
- Runs页面接入状态/Agent/发起人筛选、模式/耗时/成本状态、状态路径、检查点确认、完整事件表（seq/type/payload/幂等或回执键/时间）、原Trace链接与增量读取；旧只读路径没有自动增加新请求。
- `POST/GET /v1/local-run-schedules` 与 `/{id}`、`/{id}/execute|observe|acknowledge|cancel|reauthorize`：默认关闭，仅dev+SQLite+签名直接用户、mock Harness、本地工具分发/策略源和echo工具，拒绝可调用LLM摘要的context配置。登记冻结已发布版本摘要、输入与显式时区时间，数据库不保存用户令牌；默认到期本人显式执行。显式auto=true后仅进程内存持有本人的签名JWT，到期重验签及严格exp、身份scope、当前profile、已发布快照，复用原execute创建真实异步Run。新Run凭据沿用原服务的加密/终态清理契约。
- 自动定时是有限用户授权：due必须早于JWT exp至少5秒且在本机profile窗口内（默认/最大1680秒）。checkbox默认关闭，取消清内存凭据；重启无令牌显示requires_owner_reauthorize，仅允许本人未来时刻重新授权或到期手动执行。start_scheduler/stop_scheduler由Runtime lifespan管理，默认关闭。执行前持久EXECUTING并占用原WorkbenchScope，COMMITTED/OBSERVED仍需本人ACK；失败/丢响应保持UNKNOWN，不重投。观察仅查原session标识/原输入指纹，无因果证据则不宣称COMMITTED。10秒调用超时，30秒执行租约后才允许显式观察EXECUTING；晚到结果受状态与活动scope fence。本人列表最多20条，活动记录优先，不伪称全量。
- `0015_local_run_schedules.py` 依赖Runtime `0014`，主agent负责挂载router与本机测试profile环境变量 `RUNTIME_LOCAL_SCHEDULES=1`。

## 验证

- Python专项：19 passed / 1条既有Starlette弃用warning；日志 `docs/evidence/r2-run-console-20261105/backend-tests.log`。
- 前端单元：10项通过，涵盖未知计量、范围/检查点拒绝、真实幂等字段、后端契约逐边一致与实际路径高亮。
- vue-tsc通过；新模块mypy、3个Python文件Ruff/format、git diff --check通过。
- 浏览器专项 `r2-run-console.test.mjs` 两组已通过：真实Run筛选/诊断/14边图示及事件零写、带时区和auto默认关闭的定时预览/取消零写。最终集中浏览器15/15通过，证据 `docs/evidence/r2-run-topology-final-20261105/r2-topology-browser-final.log`。
- 写入新增测试尾部曾出现非法UTF-8/null字节；原字节保存 `/tmp/r2-run-inspector-invalid-append.bin`。仅从本任务已验证前缀和确定新增文本恢复全文，保持原断言与超时，恢复后13项复验通过，自动调度新增专项继续使用全文原子写入。没有更改文件防护策略，不推断根因。

## 原型剩余边界

1. 已实现本机mock/echo有限凭据自动定时；不承诺Runtime重启后的无人值守调度。JWT不入数据库/日志，UNKNOWN永不自动重投，COMMITTED仍需本人ACK。
2. 已由独立演练任务使用全新SQLite、隔离Redis及自有Worker完成真实SIGKILL后3.485秒接管且合成写不重复，证据见 `docs/status/r2-recovery-drill.md`；受限产品入口 `/manage/recovery` 见 `docs/status/r2-recovery-ui.md`。Run详情自身只显示lease_epoch，不能代替实际kill证据；演练限工具已落账后窗口，不扩张为外部业务exactly-once或任意当前Run故障注入。
3. 没有可信费用来源则成本未知；事件上限超过1000时不以子集计算正式统计。事件重放checkpoint与模型原生会话checkpoint明确区分。

本任务未修改共享main/messages/db/worker/Chat/router，未提交推送、接入真实业务或部署。最终前端源码摘要见 `docs/evidence/r2-run-topology-final-20261105/source-manifest.json`，后端摘要见 `docs/evidence/r2-run-console-20261105/source-manifest.json`。

## 全局集成检查补充

- 项目根目录 `node --test apps/console-web/tests/*.test.mjs apps/portal-web/tests/*.test.mjs`：530 passed，0 failed、skip。
- 项目根目录 `node --test packages/sdk-web/examples/*.test.mjs`：5 passed。
- 分别在 `apps/console-web`、`apps/portal-web` 执行 `./node_modules/.bin/vue-tsc --noEmit && ./node_modules/.bin/vite build`：两端均退出0。Console构建200modules/2.02s，Portal95modules/1.07s。仅本机产物构建，没有部署。
- 各用全新临时目录SQLite运行 `.venv/bin/alembic -c services/<runtime|console-api>/alembic.ini -x db_url=sqlite+aiosqlite:///<临时独立DB> upgrade head`：Runtime从0001至0015、Console从0001至0009_recovery_drills均退出0；SQLite实际列核验auto_requested为BOOLEAN NOT NULL DEFAULT0。
- 再各建全新临时SQLite，独立子进程设置DATABASE_URL/CONSOLE_DATABASE_URL和RUNTIME_LOCAL_SCHEDULES=0，调用各模块 `asyncio.run(init_db()); asyncio.run(engine.dispose())`：两端冷启动均退出0。未访问共享数据库。
- `git diff --check`：退出0；Run本域与Runtime0013/0014/0015、Console0007/0008/0009迁移Ruff：退出0。
- 上述准确临时DB路径、命令、revision、表/列和完整输出保存于 `docs/evidence/r2-run-console-20261105/r2-*.{log,json}`。

## 状态机图示补充

Runs诊断新增可访问SVG：七状态、十四条合法转移，终态没有出边。蓝色状态及边仅由真实inspector.state_path及相邻事件状态高亮，灰色保留完整合法拓扑。事件读取不完整时明确提示高亮只代表已读部分，不把未高亮当作未经过；当前快照状态仅标记边框，不补猜历史边。另提供完整文字转移列表。helper新增测试直接读取ai_contract/run.py，比对RunState与TRANSITIONS逐边一致，以及回路高亮与不补猜间隔状态。

`node --test apps/console-web/tests/run-inspector.test.mjs`：10 passed；Console本地 `./node_modules/.bin/vue-tsc --noEmit`：退出0。浏览器专项增加SVG存在、14边和真实高亮检查；集中最终运行日志独立为r2-topology-browser-final.log。

最终集中浏览器：15 passed，0 failed、skip，23.58秒；新状态图断言及本域两项均通过。证据归档独立目录 `docs/evidence/r2-run-topology-final-20261105`，未覆盖历史14项日志。
