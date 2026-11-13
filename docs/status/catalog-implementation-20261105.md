# C：最小授权能力检索实现（2026-11-05）

## 已实现

新增独立 APIRouter：`GET /agents/{agent_id}/versions/{version}/capability-catalog?query=...&limit=1..20`。主 agent 负责在 Console `main.py` 中挂载；本任务没有修改共享入口。

1. 复用 Console ADMIN / Agent 归属及租户版本读取，拒绝未保存版本。
2. 显式直接用户令牌，仅发往既有本机 Runtime `/v1/workbench/identity`，取得验签后回执；严格核对 `tenant_id == op.tenant`、`subject == human:{op.user}`，不猜测 username/UUID 别名，不把开发角色头当用户验签。不使用会升级到服务身份的 `runtime_client.call`。
3. Gateway `POST /capabilities/search` 复用现成 `gateway_client.request`。Agent、版本、租户、discovery.scope 均取持久草稿；保留服务身份与用户身份分离；不接受请求覆盖scope/tenant。
4. 返回仅允许 `allow` / `require_approval` 的工具引用；后者仅表示需审批，不代表可以直接执行。严格校验上游形状、租户、重复及上限，失败不转为空成功。构建器 `config.tools` 使用工具 `name`，`id` 为能力ID。
5. 读取期间重新核对归属和完整配置摘要，草稿改变拒绝409。所有读取与拒绝/参数错误均 `no-store`，无令牌持久化、无工具执行、无写草稿。
6. 返回 `complete=false`、`snapshot_guaranteed=false` 和 `selection_status=verified_matches/no_verified_matches`。这是有界策略搜索，不是全量目录或未来执行授权。

## 明确剩余差异

- Skill 上架清单只做租户过滤，不能证明逐主体选择许可，故返回 `skills.status=not_supported` 与空 items，未包装成成功目录。
- Gateway 的空搜索不能区分无候选、策略拒绝或策略内部失败关闭；`no_verified_matches` 仅表示本次没有可核验匹配，不证明没有能力。跨服务目录快照和完整枚举尚未实现。
- 不引入OIDC用户名别名映射；正式 sub 为UUID时，Console op.user须使用对应主体标识或后续补受信映射，不能以任意ops角色配alice令牌。
- 本首版身份源限loopback；正式可信远端身份源及外部接入不属于本次执行范围。
- 主 agent 尚需集成路由、前端读取和合成环境签名端到端验证；本报告不将进程内HTTP替身称为真实IdP/Gateway验收。

## 本任务验证

- `.venv/bin/python -m pytest services/console-api/tests/test_prototype_capability_catalog.py -q`：**33 passed / 1 warning**。告警为既有 Starlette/anyio 弃用提示。测试使用临时Console DB及httpx进程内替身，零真实业务/模型调用。
- `.venv/bin/mypy --follow-imports=silent services/console-api/src/console_api/capability_catalog.py`：通过（1源码文件）。首轮 APIRoute override 的 Awaitable 类型不匹配已改为 Coroutine 后复验通过。
- `.venv/bin/ruff check ...` 与 `ruff format --check ...`：两个本任务文件通过。
- 未执行全仓测试、未提交/推送、未接入真实业务、未部署。没有修改其他 agent 所有文件或历史桌面诊断。

## 文件摘要

- `services/console-api/src/console_api/capability_catalog.py`：`d79ba398b33f60e4accdb5e5fb192c184e8a4ac4d097030f730bdab5dff84ec1`
- `services/console-api/tests/test_prototype_capability_catalog.py`：`62273c418be1f2e307c1724944f4dff7c52f119f32bd10138e919f5a3aa3cf66`
