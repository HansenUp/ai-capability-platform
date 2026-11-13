# P1片验收场景冻结（2026-11-11，父B；执行前不再改输入/oracle）

判据：`docs/status/selected-p1-criteria-b3-20261111.json`（C-SEL-11..15，FROZEN_UNISSUED）
基线：`fixed-candidate-13b`（bd591c54…）+ P1-A/B/C 改动
证据目录：`docs/evidence/weekly-builder-delivery-20261113/selected-p1/{live.json,summary.md,raw/,api/}`

## P1-E2E-01 页面三态显式保存与双入口（C-SEL-13/14）

- **对象**：新合成 Agent（**不预置config.tools**，由页面显式选择产生）`sel-p1-<ts>@1`
- **操作**：`/manage/builder` 第3步 → **显式选 selected** → 勾选 ticket.get/ticket.search → 人工确认保存
- **oracle**：
  1. 保存回执中 `config.tools` 由页面显式选择产生，非推导；revision 递增
  2. `/manage/builder?agent=…&version=1` 读回三态为 **selected（持久化态，非只读推导）**、tools 精确一致、full4 一致
  3. 对话入口（`/manage/builder-assistant` 会话卡）同 revision 读取三态/full4 **与表单一致**
  4. unsupported 工具显式改回 none 可保存（不静默转换）

## P1-E2E-02 正式Run准入与撤权零副作用（C-SEL-11）

- **前提**：P1-E2E-01 对象完成 0% 预发布（既有路径），确保存在已发布 selected 版本
- **正向**：`/manage/debug`（或产品正式Run入口）发起正式Run → 准入通过 → **建 Run 并执行**；Run 事件含工具调用
- **阴性（核心）**：撤销 ticket 授权（fixture 目录绑定删除）→ 再次发起正式Run → **403 带 code**；拒绝前后按 agent 过滤计数：`Run`/`RunEventRow`/`ToolOperation`/`WorkbenchAttempt` 行数**全等**，AgentVersion(revision+四字段)**全等**，`runner.drive=0`，响应含 `code`
- **恢复**：恢复授权后同一路径可成功建 Run（证明拒绝非永久）

## P1-E2E-03 回归子Run准入（C-SEL-12）

- **正向**：基于已完成 Run 固化 → 新回归 → 子 Run 正常创建并执行
- **阴性**：撤权后启动新回归 → parent 落显式终态（`REJECTED_NO_EFFECT`/`STOPPED_PARTIAL`）、child `DENIED_<CODE>`、**不建 child Run/事件/Operation**、`pass_rate=None`、parent revision 单次 +1

## P1-E2E-04 协议三字段与恢复如实标注（C-SEL-15）

- 准入回执含 `execution_kind`/`dispatch_state`/`continuation_available`
- draft 与正式 Run 的 `execution_kind` 正确区分
- unknown 恢复场景：`continuation_available=false` 且标注 `readonly_recovery`（**不得**冒称租约续跑）
- 客户端伪造三字段 → Console 拒绝采纳

## 纪律

- 顺序：01 → 02 → 03 → 04；任一步失败即停，保留原证据不重投
- 页面操作为主；API 辅助断言须原样归档并标注"API级"
- 模型派发期望 0（fixture 无NL规划；工具经 `!tool` 约定触发）
- 结束 SIGTERM + 显式终止孤儿 + 端口/临时目录清理验证
- 不降判据、不改 oracle、不以 fixture seed 冒称页面保存（B3反例红线）
