# F 草稿只读准备与批量预检实现报告

日期：2026-11-05。范围：R1 C2/C4只读准备；真实草稿试跑、正式批量发布/下线仍未实现。独立router已完成，main路由和前端由主agent集成。

## 已实现

- `GET /agents/{agent_id}/versions/{version}/debug-readiness`：读取同租户且有管理归属的版本，规范化配置SHA256，输出本地结构问题、模型/Harness/工具/Skill摘要、当前本地闸门策略与已有后续流程。
- `POST /agents/preflight`：仅只读计算，最多20个显式目标，重复/额外字段拒绝；逐项授权，未知/无权统一unavailable，旧摘要不匹配返回changed且不附新配置。
- 复用Console ADMIN/归属与租户边界。成功和错误均no-store；不返回提示词、原始config或扩展密文。没有Runtime/Gateway/Langfuse调用、没有写DB/审计、没有模型或工具执行。
- 缺省tools如实报告配置默认echo，显式[]保持空；自定义core_tool_limit不改写。摘要字段为configured_tool_names，不声称已获授权/发现/实际安装。

## 明确边界

`validation_scope=local_structural_subset`，`configuration_valid`仅代表已检查字段的本地结构，`runtime_validation/model_connectivity/skill_verification/capability_authorization`均not_checked；评测status=not_checked。`draft_execution_supported=false`、`mutations=false`，不提供假usage或评测通过。没有不可变草稿执行快照前，不隐藏发布或暴露allow_unpublished。

config_digest与C目录采用同样的prompt/model/harness/config canonical SHA256；expected_digest不是授权/版本状态/评测证据快照。读取与批量均声明snapshot_guaranteed=false。用户须在实际发布或执行时走既有后端复核。

Console操作者认证沿用现有开发头/可信网关部署契约；本次不是新增正式用户鉴权完成证明。

## 验证

23项定向测试通过，1条既有Starlette/AnyIO弃用警告；Ruff lint/format通过；mypy单模块通过。测试覆盖默认/显式空工具、元信息和自定义上限不改写、无外部请求、无状态/审计变更、结构错误、Skill扩展不泄露、租户/管理归属、批量部分不可用、摘要过时、20项上限/重复/写式输入拒绝和USER拒绝。

命令：

```sh
.venv/bin/pytest -q services/console-api/tests/test_prototype_agent_preflight.py
.venv/bin/ruff check services/console-api/src/console_api/agent_preflight.py services/console-api/tests/test_prototype_agent_preflight.py
.venv/bin/ruff format --check services/console-api/src/console_api/agent_preflight.py services/console-api/tests/test_prototype_agent_preflight.py
.venv/bin/mypy --follow-imports=silent services/console-api/src/console_api/agent_preflight.py
```

首轮mypy发现FastAPI路由handler返回类型需Coroutine而非Awaitable；已修正并复验，不改变行为或跳过规则。

## 源码摘要

- `services/console-api/src/console_api/agent_preflight.py`：`6a64ef192bfbe11e4bf295b36b119fc3a80e66b2179488e8383e1192f700c2b9`
- `services/console-api/tests/test_prototype_agent_preflight.py`：`2d4738ede4b147a9ad8a4d2f68171bb36489c2ee7961e7b4613ee0374a30a445`

只修改本任务两个新源码/测试文件与此报告，未修改共享main.py、全局清单、前端、DB或其他agent文件。未提交推送，无真实业务/模型/生产操作。
