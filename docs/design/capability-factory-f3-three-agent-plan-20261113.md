# F3批：MCP Schema同步评审 + 调用测试台 + Skill沙箱试跑 三路计划（2026-11-13）

用户指示：暂缓演示验收，先执行F3与后续工作，多子agent并行。本批为能力工厂三部曲收官（设计依据 capability-factory-design-20261112.md §2/§3 + §8 D8契约），并**顺带收口C批3个blockers中的2个**（真实执行器通道、Skill链级联）与1个重判（知识复用口径）。

基线：候选16（`6dca5abb…`）。授权边界不变：仅本地合成/不真实业务/付费模型/生产/通知/不提交推送；判据先行；不降标准。

## 范围（F3 = 设计§2补全 + §3补全 + C批收口）

1. **MCP Schema同步与评审**：手动同步（拉取server工具Schema）→ 不可变schema快照版本 + **diff视图**（新增/变更/删除参数）→ 评审确认才更新能力定义；漂移期间准入按既有SCHEMA_STALE拒绝。不新建状态机（复用registry published/retired + 快照不可变，模式对齐KB索引版本）。
2. **MCP调用测试台**：选工具→Schema生成表单→**真实调用**（经网关真实HTTP transport到达回环MCP server，tools/call≥1+响应回传+耗时+审计留痕）→原始结果/脱敏预览。试跑强制test invocation标记（不产生业务写；write级工具须dry_run声明否则409+留痕）。
3. **Skill沙箱试跑**：上传后/提交审核前，隔离环境跑声明样例（input→output观测）；只产生sandbox记录（审计可读），**不进S9评测状态机不产生评测结论**；S9 eval回放仍为审核后正式链。
4. **Skill真实全链证据（解锁C-CAP-02高档/05/08）**：录入→沙箱试跑→eval回放→双人审批→listed→挂载→运行生效→revoke阴性，一条端到端。
5. **C-CAP-03/07重判**：B3以R-KB批新KB对象证据（rag-factory/parent-e2e S12：回答带引用+span逐字回溯）重判知识复用口径两项，输出addendum。
6. **C批顺手项（同文件唯一作者顺带）**：C-CAP-09"页面撤权动作"（B1在目录/Skills页内做）；准入拒绝code页面可见性（punch P1-③同面）。

### 父预裁决（对齐R-KB Q1-Q6模式，agent不阻塞）

- **Q1 调用档位**：测试台"真实通道档"=网关真实HTTP transport到回环MCP server（本地合成边界内），如实标注不冒称外部生产连接器；TOOL_DISPATCH=local合成基线保留为回退路径。write级工具测试台默认拒绝除非工具声明支持dry_run。
- **Q2 Schema评审**：同步产生pending快照+diff；确认→published新schema_version；拒绝→保持旧版；期间准入SCHEMA_STALE（复用）。无新状态机。
- **Q3 沙箱边界**：sandbox_execution仅审计记录；S9状态机零改动。
- **Q4 存储**：schema快照不可变版本表（纯增量迁移0025，模式对齐0024；B2写迁移文件，父审批执行）。
- **Q5 定期同步**：F3只做手动同步+漂移检测；定时轮询留F4。

## 三路分工

| 路 | 首切片 | 唯一文件认领 |
|---|---|---|
| B3 | 冻结F3判据（F3-MCP-01../F3-SKL-01..含反例：假diff/绕评审静默更新/测试台产生业务写/沙箱逃逸进S9/漂移不拒）+ C-CAP-03/07重判addendum | docs/status/capability-factory-f3-criteria-b3-20261113.{json,md} + c-cap-verdict-addendum |
| B2 | ①GW Schema同步/快照/diff/评审API ②测试台API（真实transport+test标记+审计+write防护）③Skill沙箱API ④迁移0025 ⑤C批准入code透传复用核对 | GW/RT/CON相关新模块+tests（照b2-server-map.md接线点；**不改B1前端**；迁移文件B2写父执行） |
| B1 | ①Schema diff评审视图 ②调用测试台UI（Schema表单/结果/耗时/脱敏/审计入口）③Skill沙箱试跑UI ④目录页撤权动作+准入code可见（C-CAP-09/ punch③）⑤adapter单点 | apps/console-web相关组件+tests（**不改服务端**） |

父：迁移0025审批执行、共享路由接线、真实通道fixture决策（launcher env如需扩展）、单lane E2E（含Skill全链+错配阴性+Schema漂移链）、候选17、账本F3。

## 纪律

判据冻结前B1/B2只读设计（先交摸底/design切片，轮询criteria文件出现后再实现）；复用不另建（S9状态机/网关PDP/准入/审计全复用）；每大切片定向测试绿再推进；真实HTTP仅回环；pytest从仓库根目录跑（子目录cwd会环境错乱）；.vue长行grep用python字节搜索；账本记F3批。旧证据/候选16不篡改。

## 后续（F3后排队，不在本批）

F4（多格式MD/PDF路线、A/B对比视图、重索引队列、定时Schema轮询）；WK剩余7项；P1 punch余项；R2收口评审材料（181对照三分清单）；演示runbook升级（含C批/R-KB/F3路线）待用户验收时一并做。
