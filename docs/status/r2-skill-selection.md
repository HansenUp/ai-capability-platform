# R2 Skill 选择后端验收

范围：原型 Console 四步搭建中的 Skill 引用选择；仅本机合成开发，不执行工具、真实接入、部署或提交。

新增 `GET /agents/{agent_id}/versions/{version}/skill-catalog?limit=1..20`，沿用已挂载的 capability_catalog router，无需新增 main 注册。请求必须是 Console ADMIN、已分配 Agent、存在的同租户版本，且 Runtime 验签的用户身份与操作人/租户一致。拒绝主体、租户、scope 等请求覆盖与重复查询参数。全部响应 no-store。

返回 `items[{name,version,manifest_sha256,risk_level,capabilities,requires_approval}]` 及身份、配置 digest、检查时间、`source=gateway_skill_policy`、`complete=false`、`snapshot_guaranteed=false`。前端选择保存现有 `config.skills=[{name,version}]`，发布与执行继续复用既有锁与授权闸门。

验证链：Gateway `/skills?status=listed` 仅作候选；逐候选读取版本详情校验同租户、名称版本、listed 和清单引用；逐个清单依赖 POST `/authz/check` 传递当前用户令牌和保存的 Agent/版本/租户；deny 不展示，require_approval 明示待审批；政策不可用不能表现成空成功。`/skills/resolve` 再验证所有依赖属于已保存 tools/discovery scope，且返回唯一锁与前次 manifest hash 一致；再次读取详情检查撤销/变化；再次读取 Agent 配置检测并发变更。没有请求参数指定的主体，没有服务身份代替用户许可，没有 listed 直接作为授权。

有界策略：上游每响应最多 1MiB；列表本身无分页，因此最多检查前 limit 个候选（非全量目录，不补齐被拒条目），每项最多 50 个依赖；resolve 响应最多 16KiB。逐请求 10 秒超时。该目录不是永久授权或一致性快照；发布、隔离试跑和实际执行仍需重新校验。

剩余差异：DataHub ReviewedExecutor 已在 query 执行时验证用户、版本绑定及主体策略，但没有供搭建页独立挂载的授权数据集/知识库引用目录与持久化契约。现有 data/knowledge 能力可复用 tools/discovery 授权引用、前端按 system 分组；不能据此宣称独立知识库或数据集挂载完成。旧 capability-catalog 的 skills 状态保留兼容，但原因已指向新的独立验证端点。

测试覆盖：当前身份与依赖裁决、要求审批、跨身份/跨租户/低角色/无令牌、重复与超限参数、来源失败与 policy_unavailable、拒绝后再次请求、缺少已保存授权、错误锁 hash、处理中撤销、清单引用/数量/畸形字段、并发 Agent 配置变化。全部 HTTP 来源为进程内 MockTransport，数据库使用已有隔离 SQLite fixture。

执行命令：

```sh
.venv/bin/python -m pytest services/console-api/tests/test_r2_skill_selection.py services/console-api/tests/test_prototype_capability_catalog.py -q
.venv/bin/python -m mypy --follow-imports=silent services/console-api/src/console_api/capability_catalog.py
.venv/bin/ruff check services/console-api/src/console_api/capability_catalog.py services/console-api/tests/test_r2_skill_selection.py
.venv/bin/ruff format --check services/console-api/src/console_api/capability_catalog.py services/console-api/tests/test_r2_skill_selection.py
git diff --check
```

最终结果：49 项通过（新增 16 项、现有目录 33 项），1 条现有 Starlette/anyio 弃用警告；mypy、Ruff、格式、diff 检查通过。浏览器及前端集成由主 agent 集中验收。

过程异常：向本任务新增测试文件 shell 追加时出现非法 UTF-8，已保存 `/tmp/r2-skill-test-invalid-append.bin`。从此前已通过的完整有效前缀和确定新增测试源码用 write_text 恢复本任务新文件，保持产品校验与测试断言，随后重跑原验证；未推断环境根因。
