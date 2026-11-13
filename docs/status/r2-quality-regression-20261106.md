# D：正式Run质量回归实现与定向验证

日期：2026-11-06。状态：作者定向验证通过，待主agent独立审查与组合验收。未提交、未推送，不是R2整体完成。

## 实现

- `services/runtime/src/runtime/quality/regression.py`：独立父/子账本ORM、执行范围约束、私有读取、Run/输入/事件/快照绑定与精确文本评分。
- `services/runtime/src/runtime/api/quality_regressions.py`：显式开始、只读按ID/原request_id恢复、取消。父与子Run ID预留先落账，只有首次创建请求可启动；UUID幂等重试只返回已存在记录。
- `services/runtime/tests/test_r2_quality_regression.py`：10项实际Run/持久化/拒绝/恢复专项。

正式执行复用`runner.persist_run`的原子并发准入及`runner.drive`的预算、Schema和事件链。Run及相同初始RunInput同事务写入；`durable=False`明确不启用Worker/reaper自动重放。不存在另一个手造成功状态机。run.created.rollout绑定父/样例/快照摘要，session_id绑定父，独立子表run_id唯一；评分重新读取权威输入和连续事件，不信客户端或缓存verdict。

复用域分离的`workbench.lock_scope`事务锁序列化同tenant/subject/Agent的新开始请求；未知、执行中或取消待确认不能通过更换request_id、数据集或版本绕过。锁不设置原工作台active_attempt。单个子项开始与父取消通过父行更新序列化，避免取消后继续新建子Run。

## 验证

命令（仓库根）：

```sh
.venv/bin/python -m pytest services/runtime/tests/test_r2_quality_regression.py -q
.venv/bin/ruff check services/runtime/src/runtime/quality/regression.py services/runtime/src/runtime/api/quality_regressions.py services/runtime/tests/test_r2_quality_regression.py
.venv/bin/mypy services/runtime/src/runtime/quality/regression.py services/runtime/src/runtime/api/quality_regressions.py
```

结果：10通过，1项既有Starlette TestClient弃用warning；Ruff通过；两个生产模块mypy通过。测试由既有client启动走主agent0019正式迁移，没有用测试create_table替代迁移。

覆盖：真实模型自由Run完成及一次派发；同UUID并发只有一个父/子；同键异payload409；本人/租户隔离；candidate digest/机密配置拒绝；事件绑定被改后不可验证；启动响应中断UNKNOWN且GET/重试不再执行、新键不能绕过；取消未知Run；首项准入拒绝无Run为REJECTED_NO_EFFECT；已有完成子项后第二项准入拒绝为STOPPED_PARTIAL并保留完整分母；422不回显私密输入。

初次测试有1失败：fixture期待Mock工具数为0，实际组装包含平台只读read_artifact元工具，结果是1。修正fixture期待后10通过，未改变生产评分断言或省略该工具；任何实际工具调用事件仍使样例不可验证。

## 有界范围与待验

仅模型自由、public、显式tools:[]、无Skill/挂载/检索/Hook/发现/交互的候选。平台既有read_artifact元工具仍可能出现在工具Schema中，但本批不允许实际工具调用获得发布质量资格。预发布候选仍须正常已发布且0%白名单允许本人执行；不静默创建或发布候选。不是通用语义评测、任意模型质量或完整权限产品。

当前定向测试使用测试Principal依赖覆盖，签名身份与跨服务发布链由主agent组合验收覆盖；本报告不将其称为生产身份验收。异常停止保持UNKNOWN而不派发新子Run；取消仅按实际正式Run终态核对，不宣称撤销已发生效果。共享工件、真实模型、外部数据库、正式生产调度未覆盖。

所有权交接：上述两个生产模块、专项测试与本报告已交主agent；共享main/迁移/SDK/全局清单未由D修改。
