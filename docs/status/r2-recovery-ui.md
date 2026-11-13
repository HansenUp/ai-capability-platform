# R2 故障恢复演练交互入口

日期：2026-11-05。本机合成范围；不执行真实业务接入、生产部署或任意目标故障注入。

对应原型 console.runs.05；补充的受限产品页为 `/manage/recovery`。不据此宣称 node.drill 全部编排与路由动画已完成。

## 实现与集成

新增 `recovery_drills.router`，主agent挂载到 `/console`；lifespan在数据库迁移后调用 `await recovery_drills.start()`，退出调用 `await recovery_drills.stop()`。迁移0009依赖0008租户治理。

- `GET /console/recovery-drills/identity`：核对当前用户和管理员权限。
- `POST /console/recovery-drills`：仅接受新UUID `drill_id` 与严格布尔 `confirm: true`；持久化后后台启动固定仓库脚本。重复同ID只读取原回执，不再次执行。
- `GET /console/recovery-drills`：最近20条本人、本租户历史。
- `GET /console/recovery-drills/{id}`：本人、本租户原结果；跨身份404。

开关 `CONSOLE_LOCAL_RECOVERY_DRILL=1`、`CONSOLE_ENV=dev`、SQLite与loopback Runtime缺一不运行。Console至少TENANT_ADMIN。每次请求均用用户JWT调用现有Runtime身份验签接口，要求human主体与Console用户/租户绑定、拒绝委派actor；同JWT以stream访问 `/admin/nodes`，只使用status、不读取节点内容。不用Console服务token代替用户。

表保存 owner/tenant/RUNNING/COMPLETED/FAILED_UNKNOWN/result。SQLite唯一active_slot限制全局最多一个活动演练。重启把遗留RUNNING标记未知，保留锁；未知结果不会自动重投或允许更换ID绕过。只有脚本成功且三项清理均明确成功才释放活动槽。未知需人工核查本机资源；本入口不提供任意进程/容器清理。

子进程命令固定为仓库 `.venv/bin/python scripts/verify_r2_isolated_recovery.py --output <本轮私有temp>/result.json`；不接收命令、路径、容器或PID。结果白名单投影epoch、耗时、事件序列、工具尝试/实际副作用及清理布尔；不返回内部文件、PID、令牌或子进程日志。终止时仅对模块自己启动的脚本发SIGTERM，等待最多30秒，不SIGKILL绕过脚本finally。脚本真实正常与SIGTERM清理证据由生命周期agent独立记录，见 [真实隔离演练](r2-recovery-drill.md)。

页面令牌仅在Vue内存，卸载清空；显式核验、勾选确认、只启动一次、手动读取历史。无自动轮询/自动重发；未知明确说明。浏览器契约测试全部HTTP替身，不会启动Docker。

## 定向测试

API专项：**9 passed**（日志 `/tmp/r2-recovery-ui-tests.log`）；`.venv/bin/python -m pytest services/console-api/tests/test_r2_recovery_drills.py -q`，替身身份/HTTP/子进程；覆盖默认禁用、Console角色、用户绑定、平台管理员/委派拒绝、严格确认body、单次ID、全局活动互斥、跨租户隐藏、重启未知与结果丢失不重发、固定命令和私有输出、成功投影与SIGTERM。

静态检查：Ruff与format、单模块mypy、Console vue-tsc通过。浏览器文件 `r2-recovery-drill.test.mjs` 已纳入集中 `verify_s12_browser.mjs --r2-console` 列表；**独立浏览器2 passed**，日志 `/tmp/r2-recovery-browser-only.log`；临时Vite+现有本机Playwright，全部API替身，不启动Console/Runtime/Docker。正常与502未知两条交互均通过，临时Vite、浏览器及cache已退出清理。

本agent未启动真实Docker或业务运行。真实API验收由主agent在显式开关与管理员human JWT下POST新UUID，再GET同ID读取真实结果；通用浏览器启动器不默认开启演练开关。
