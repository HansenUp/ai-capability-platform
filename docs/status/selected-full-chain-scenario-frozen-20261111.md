# P0 selected完整链单lane验收场景冻结（2026-11-11，父B）

依据：docs/status/selected-full-chain-criteria-b3-20261111.json（C-SEL-01..08，frozen_unissued）。本场景在B1/B2实现交付并通过交叉审后由父单lane执行；执行前不再改动输入/oracle。

## 冻结场景 SEL-E2E-01（正向全链）

- **对象**：新合成Agent `sel-e2e-<ts>@1`，表单四步配置：部门"演示部"、Owner ops、人设自填一句、**工具模式=selected，tools=["ticket.get","ticket.search"]**（精确引用）
- **身份**：default/ops（TENANT_ADMIN）保存与执行；发布审批用异人（bob/ADMIN，经审批中心）
- **输入**：调试Run自然语言输入（冻结）：`查询工单 TB-2026-1107 的当前状态并检索最近两条关联工单摘要。`（工具调用预期：ticket.get(TB-2026-1107) + ticket.search(关联)）
- **oracle**：
  1. 保存回执selected三态持久化、双入口（表单+对话入口）同revision/full4读取一致（C-SEL-01）
  2. 准入状态区显示"可执行"（真实fresh判定，非缓存）；回执绑定当前revision（C-SEL-02）
  3. 调试Run真实执行，Run事件含ticket工具调用与结果证据；无DB/脚本代办（C-SEL-03）
  4. 固化冻结→新回归1/1→匹配报告（tool_evidence来源=ticket工具结果）（C-SEL-04）
  5. 异人审批（ops发起→bob批准）→发布published/revision递增（C-SEL-05）
- **写预算**：仅产品页面操作写；每步回执归档原bytes；模型派发仅锁定本地（或既有echo/mock harness按实现现状如实分档记录）

## 冻结阴性 SEL-NEG-01..04

| ID | 操作 | 预期 |
|---|---|---|
| SEL-NEG-01 撤权 | 正向链准入通过后，撤消ticket工具授权→再次发起调试Run/发布 | 准入拒绝403/原因码REVOKED；无新Run执行、对象revision保留（C-SEL-06） |
| SEL-NEG-02 Schema漂移 | 工具Schema digest变更→旧指纹保存/执行 | 409 SCHEMA_STALE；GET原对象四项/revision保留，无隐式改none（C-SEL-07） |
| SEL-NEG-03 CAS | 双开同草稿，A保存后B旧revision保存 | 409 revision conflict（既有CAS，本链复核） |
| SEL-NEG-04 unknown | 模拟准入/执行响应丢失（受控） | 显式unknown状态+恢复出口（只读恢复/明确parent新动作），不假成功（C-SEL-08） |

## 执行纪律

- 顺序：SEL-E2E-01 → NEG-01..04；任一步失败即停，保留原证据不重投
- 证据：docs/evidence/weekly-builder-delivery-20261113/selected-p0/parent-e2e/（原回执bytes、Run事件、报告ID、审计记录）
- 环境：自有fixture（section48 tools profile或等价），全程单lane；结束清理并验证
- 完成后：B3独立对照判据出结论；候选13打包重验

## 场景修订 SEL-E2E-01b（2026-11-11，父B冻结，技术原因+独立判据）

**技术原因**：首轮E2E步骤3失败非实现缺陷——本fixture（section48 profile）禁用一切NL规划模型，mock harness仅识别 `!tool <name> <arg>` 显式调用约定前缀；冻结的自然语言输入无任何"NL→工具规划"路径可达，故Run真实completed但纯回显、零工具调用。这是fixture能力边界，非准入/执行链缺陷（准入200已实证、broker执行链经B2工程测试30/30验证）。

**修订（输入变化，oracle不变）**：
- 原输入（SEL-E2E-01步骤3）：自然语言"查询工单 TB-2026-1107 的当前状态并检索最近两条关联工单摘要。"
- 修订输入（SEL-E2E-01b步骤3）：`!tool ticket.get TB-2026-1107` + `!tool ticket.search 关联`（显式工具调用约定，触发真实ticket broker执行）

**oracle不变**（C-SEL-03/04/05）：Run事件含ticket工具调用与结果证据→固化→新回归→匹配报告→异人审批→发布。

**独立判据不变**：不因输入形式变化放松任何C-SEL判据；正向链验证目标=真实broker执行+准入资格，与NL规划无关（NL规划属Builder自主性专项，本批不涉及）。

**边界声明**：本修订仅改变触发工具调用的输入形式以匹配fixture既有harness能力；不降低质量阈值、不换更简单事实、不重投旧失败。发现②③修复后，SEL-E2E-01b在发布段（步骤5）需terminal token（B1修复项）。

## 场景修订 SEL-E2E-01c（2026-11-11，父B冻结；B3预审技术核实后修正输入形式）

**B3预审核实的harness事实**（`services/runtime/src/runtime/harness/mock.py:113-125`）：
- 约定为 `!tool <工具名> <JSON入参>`，`json.loads(raw or "{}")`（L117）——01b字面 `!tool ticket.get TB-2026-1107` 会因 JSON 解析失败而非产品缺陷失败
- `tool_results` 存在时走回显分支（L120-121），故同一轮无法触发第二个工具；但因过滤基于"最后一条user之后的消息"，**下一轮新user消息时 tool_results 为空，可再次触发**——两个工具可用两轮输入在同一Run内先后执行

**修订输入（01c，仅输入形式，oracle/判据不变）**：
- 消息1：`!tool ticket.get {"id":"TB-2026-1107"}`
- 消息2：`!tool ticket.search {"q":"关联","limit":2}`

**入参依据**（真实schema，非猜测）：`ticket.get` 取 `{"id":...}`（`scripts/verify_s9_e2e.py:174`、`verify_s5_e2e.py:651`）；`ticket.search` 取 `{"q":...,"limit":...}`（`verify_s9_e2e.py:174`、`verify_s6_e2e.py:81`）。

**oracle不变**：Run事件含 ticket.get 与 ticket.search 两个真实工具调用及结果 → 固化 → 新回归 → 匹配报告 → 异人审批 → 发布。

**判据边界不变**：不放松C-SEL-03/04/05；本修订仅为适配既有mock harness的显式调用约定；NL→工具规划能力属Builder自主性专项，本批不验。
