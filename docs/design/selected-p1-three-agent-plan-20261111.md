# P1片：selected链partial补齐三路计划（2026-11-11）

用户批准按推荐顺序继续。本片针对P0独立判定（`docs/evidence/weekly-builder-delivery-20261113/selected-p0/b3-final-verdict.json`）列出的真实缺口，按"安全优先"排序。基线候选：`fixed-candidate-13b`（archive sha256 `bd591c54…`）。

## 1. 本片范围（三个真缺口）

| ID | 缺口（P0判定原文要点） | 类型 | 出口 |
|---|---|---|---|
| P1-A（C-SEL-02） | 已发布 selected 版本**正式 Run 派发**（`workbench_create.py:170`）与**回归子 Run**（`quality_regressions.py:121`）未接准入；撤权后仍会建 Run，仅 broker 逐调用拒绝；准入受 `RUNTIME_SELECTED_ADMISSION` **默认关闭** | 安全 | 正式Run/子Run派发前 fresh 准入；拒绝零副作用；开关默认策略明确且有据 |
| P1-B（C-SEL-01） | 页面三态卡选中 selected 是 `config.tools` 非空的**只读推导态**，无法显式选择+人工确认保存；双入口同revision/full4无证据 | 产品 | 页面显式选择 selected 并人工保存；表单+对话双入口同revision/full4一致 |
| P1-C（C-SEL-08） | selected 回执缺 `execution_kind/dispatch_state/continuation_available`；恢复为对 COMMITTED attempt 的只读 GET，**非 CAS/Run 租约续跑** | 协议/恢复 | 字段补齐；unknown 恢复语义明确（真续跑或明确降级表述） |

顺序：**P1-A（安全）优先**，B/C并行；B3先冻结本片判据（C-SEL-11..15 新增编号，不改旧01–08）。

## 2. 三路分工与文件认领

| 路 | 唯一文件 | 内容 |
|---|---|---|
| B3 判据 | `docs/status/selected-p1-criteria-b3-20261111.{md,json}` | 冻结P1-A/B/C三组判据（可证伪+证据分档+复用边界），不改旧判据 |
| B2 服务端 | `services/console-api/src/console_api/builder_execution_preflight_v1.py`（扩展）、`services/runtime/src/runtime/api/workbench_create.py`、`services/runtime/src/runtime/api/quality_regressions.py`、`services/runtime/src/runtime/execution/selected_admission_v1.py`（如需）、对应用例 | P1-A 正式Run/子Run接入准入+开关默认策略；P1-C 回执字段与恢复语义 |
| B1 产品 | `apps/console-web/src/views/AgentBuilder.vue`、`BuilderAssistant.vue`（如涉）、`components/BuilderToolCompatibility.vue`、`selected-admission.ts`（如需）、browser tests | P1-B 三态卡显式选择+人工保存+双入口同revision/full4 |

父（B主agent）：共享路由/main接线、迁移（如需）、最终集成、单lane产品验收、候选14打包、全局账本。

## 3. 纪律

- B3判据冻结前，B1/B2只做只读摸底与设计，不改生产行为
- 不降判据；不因"页面可推导"而跳过显式选择+人工保存证据
- 正式Run/子Run准入必须**拒绝零副作用**（不建Run、不动revision、不产生事件）
- 开关默认策略必须有书面依据（安全默认 vs 兼容默认），不得含糊
- 仅本地合成；单lane产品验收；新写子Run新异人审批；不提交推送
- 完成后：候选14打包+受影响重验（含候选13b基线对照）、B3独立判定、全局回写

## 4. 完成出口

- P1-A：撤权后正式Run与回归子Run**均被准入拒绝且零副作用**（真实服务端+产品路径）；开关默认策略写入文档并有测试守护
- P1-B：页面三态卡可显式选 selected→人工保存→双入口同revision/full4一致（真实浏览器证据）
- P1-C：回执含三字段；unknown 恢复路径如实标注（真续跑或明确"只读恢复"），不冒称租约续跑
- B3独立判定通过或明确未达；候选14工程复现PASS
