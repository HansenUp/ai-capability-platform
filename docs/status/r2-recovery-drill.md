# R2 本机隔离 Worker 故障接管演练

状态：2026-11-05 已完成真实进程故障与验收；仅本机合成资源。

## 交付入口

```bash
.venv/bin/python scripts/verify_r2_isolated_recovery.py --output /tmp/r2-recovery-new.json
```

必须指定不存在的结果文件，需要本机 Docker、已缓存的官方 `redis:7-alpine` 镜像与 loopback 监听权限；脚本使用 `--pull never`，不会自动下载镜像。JSON 的 `passed` 是验收判定；失败非零退出并记录错误。每次临时目录路径在 JSON `workspace` 中，保留 Runtime SQLite、工具效果 SQLite、子进程日志和验签标记用于复核。

没有修改 Runtime/Console 核心或前端，没有访问共享 Redis/MySQL/Keycloak，没有使用共享 `verify_s7_e2e.py`，没有真实模型调用、业务写入或生产部署。

## 真实执行链及隔离边界

1. 父进程生成本轮 RSA 密钥，在随机 loopback 端口提供 JWKS；签发 300 秒有效的合成 JWT。
2. 新建随机名/独立标签的官方 Redis 容器，仅绑定 `127.0.0.1` 随机端口，不挂载共享卷。清理仅使用本轮 `docker run` 返回的 64 位容器 ID，绝不按名称匹配其他资源，无 FLUSH/pause 操作。
3. 全新私有临时 SQLite 经现有 ORM metadata 初始化；这是演练数据建表，不替代迁移验证。子进程清空集成环境设置，仅保留少量系统变量，强制 dev/mock/local-dispatch/auth-required、临时 SQLite、本轮 Redis/JWKS。子进程入口检查临时目录及父进程保存的 endpoint scope，拒绝共享地址、用户信息和 scope 替换。
4. Seed 子进程、Worker A、Worker B 分别通过现有 `runtime.api.auth.verify_jwt` 使用真实 HTTP loopback JWKS 完成 RS256 验签，三次 JWKS 拉取有实际计数。
5. Seed 通过现有 `runner.create_run(... durable=True, credential=...)` 持久化 Run 并通过现有队列 enqueue。
6. 两个独立 OS Worker 进程调用现有 `runtime.worker.__main__.main`，使用真实 Redis Stream、SQL 租约、reaper、fence、`drive_durable`、工具闸门和事件日志。只替换合成 MockHarness 场景/本地工具效果：低风险写通过现有测试策略 fixture；每次真实工具调用写入 attempts 表，按运行时幂等键写入独立 effects 表。不是另建执行器。
7. Worker A 在写工具完成并持久化结果后、下一 Mock 轮等待。父进程读取 SQL 确认 owner 包含 Worker A 的准确 PID、epoch=1 后启动 Worker B，并对本轮 A 进程发送真正 SIGKILL，校验 returncode=-9。
8. Worker B 通过现有 Redis/reaper 和到期租约接管。要求 60 秒内 completed、epoch 递增、全部事件 seq 从1到 last_seq 连续，实际工具 attempts=1/effects=1，唯一 ToolOperation=executed。
9. finally 仅停止本轮子进程（包括 seed 超时路径）并删除本轮容器、关闭本轮 JWKS、删除 JWT 明文与临时库凭据行；结果文件独占创建。私钥仅内存，不输出 JWT。父进程收到 SIGTERM 或 Ctrl-C 会进入同一 finally 清理并输出 passed=false；禁止使用 SIGKILL 终止父进程，后者无法执行清理。调用方应发送一次 SIGTERM 并等待最多30秒清理。

## 最终验收实测

机器结果：`/tmp/r2-recovery-drill-acceptance.json`。

| 项目 | 实测 |
| --- | --- |
| Run | `run_b55ba0fd65ee4185a0a0` |
| 真正被杀 Worker A PID / exit | `95936` / `-9` |
| 被杀前 lease owner | `drill-a:95936:149d5cfb` |
| 接续 Worker B PID | `95938` |
| 租约 epoch | `1 → 2` |
| 60s 内恢复 | **3.485 秒** |
| 最终状态 | `completed` |
| 事件 seq | `1..15` 连续，无重复 |
| 工具实际调用 / 效果条数 | **1 / 1** |
| ToolOperation | 唯一记录，`executed` |
| JWKS 实际拉取 | **3 次** |
| 资源清理 | 所有本轮子进程退出、精确容器删除、JWT删除 |
| Redis container ID | `aa1f932798d530fd972cffc27b977425a1267f146d0b89a3c62dd50c0d305b66`（已删除） |
| 保留证据目录 | `/var/folders/57/4jrkpsv12rx3jvcbgj30b34h0000gn/T/r2-isolated-recovery-9oa6mvdq` |

安全边界单测：`services/runtime/tests/test_r2_isolated_recovery_script.py` **6 passed**；仅已有 Starlette/anyio 弃用警告。Ruff lint、format 与定向 diff 检查通过。

## 边界和后续触发建议

本轮证明“工具结果已落账后、Run 尚在途”的真实 Worker 崩溃接续，不把它扩张为外部业务系统 exactly-once 证明。工具发出后结果未知的崩溃窗口仍须沿用现有 INPUT_REQUIRED/对账语义，不能自动重试未知写入。本轮未故障注入数据库或 Redis，也未操作 IdP。

Run 页后续可增加本机演练显式触发入口，调用本脚本并读取本轮 JSON：必须保持 dev/default-off、本机执行、不可由任意用户传 Redis URL/DB 路径/容器 ID，显示独立合成 Run 与真实业务 Run 的区别。此报告不表示前端入口已经接入。

首次 sandbox 内尝试在 loopback bind 处被 OS 权限拒绝，结果为 false；随后使用工具审批允许的本机隔离执行通过。最终代码连续真实复验通过，未修改生产校验来绕过限制。

## 显式停止实测

对运行到本轮 Worker 工具落账检查点的父演练进程发送 SIGTERM，进程 exit=1，机器结果 `/tmp/r2-recovery-drill-cancel.json` 为 `passed=false`、`InterruptedError: parent received signal 15; cleaning owned resources`；`worker_pids_exited`、`owned_container_removed`、`token_removed` 全为 true。只清理本轮容器 `0aee87da95426452cf6099c4c71ac085e56f28963e82690c339ad1d1a40f2060`，未停止其他容器。
