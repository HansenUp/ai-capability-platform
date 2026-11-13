# R0–R2 六子agent并行实施计划

状态：2026-11-05用户已明确授权执行；覆盖V2评审稿此前的待审批限制。范围仍为R0–R2，R3–R9保留路线。真实业务、付费模型、正式通知、生产部署和提交推送暂不执行。

## 调度与文件所有权

当前环境最多同时运行主agent与3个子agent，故6个独立角色分批调度，不声称6个子agent同时运行。首批A/B/C；完成一个即释放槽位启动下一项。主agent负责共享入口、接口整合、冲突处理、浏览器验收与全局状态，避免并行编辑同一文件。

| agent | 工作 | 唯一写入范围 | 依赖与出口 |
|---|---|---|---|
| A 基线评审 | R0候选归类、证据/源码核对、阻塞缺陷 | docs/status/r0-baseline-review-20261105.md、r0-candidate-manifest.json | 首批启动；交付可审阅范围和风险，不修改应用 |
| B 核心契约 | R1目录/草稿试跑/审批/批量生命周期的复用分析与最小契约 | docs/design/core-contracts-r1.md、r1-acceptance-cases.json | 首批启动；尽早把真实端点与权限规则交给C/D/F |
| C 授权目录 | 新Console只读授权能力目录和定向测试 | console_api/capability_catalog.py、test_prototype_capability_catalog.py及独立报告 | 首批启动，与B协商；主agent挂载路由，不从已有配置推断授权 |
| D 审批收件箱 | 当前用户可审批的他人待办、最小披露与租户/角色边界 | Runtime独立API模块和对应新测试、独立报告 | A或B完成后启动；复用现有审批资格与事件，不创建新批准状态机 |
| E 搭建前端 | 四步搭建接真实授权目录，保留错误/未知/已绑定引用 | AgentBuilder.vue、独立目录客户端辅助模块与新测试、独立报告 | 槽位释放后启动，依赖C响应契约；不改共享App/router/Chat |
| F 草稿隔离调试 | 核验并实现可安全复用的隔离草稿调试基础；不能静默正式发布 | 先由主agent确认独立模块文件范围，新增专项测试/报告 | 依赖B草稿契约；语义未决时给出明确阻塞与最小安全实现，不伪造完成 |

## 主agent集成

1. 审阅A/B的阻塞项，将可实施契约固定后挂载C/D/F的独立模块。共享main.py、App/router/Chat、SDK和全局验收清单仅由主agent修改。
2. 将审批页面连接真实受权队列，核验搭建目录与后端一致，验证取消不写、断连未知不重投、切换身份清空。
3. 每个子agent只运行其定向检查，集中浏览器与受影响回归由主agent统一运行，避免每人重复全仓测试或同时占用浏览器环境。
4. 汇总每项实际代码/测试/缺口，更新项目状态。未通过的原型条目继续保留，不将本批进展标成R2全部39视图完成。

## 交付边界

这是R0–R2的首个并行执行批次，不把六个agent的任务完成等同于R0–R2全量验收。批量生命周期、影响预演、知识挂载、完整调试与评测等尚未收口项，依契约与原型清单继续排序；不得扩大到R3–R9或真实部署。

## 本批结果

六个独立任务均已交付，主agent集中集成与验收通过；40项浏览器、75项新增后端专项、110项受影响后端回归、467项Web单元、双端类型/构建、mypy/Ruff/格式与OpenAPI检查通过。报告见 `../evidence/r0-r2-parallel-20261105/acceptance.md`。真实草稿执行、完整批量生命周期等差异仍保留，R2不标整体完成。


## 当前小批分工（R2产品闭环＋关键架构缺口）

保留上文六角色历史；本批为主agent+最多3个子agent，不同时铺开产品域。

| 角色 | 唯一源码所有权 | 出口 |
|---|---|---|
| A1 模型版本 | 新model_versions模块、llm/client、admin.py模型检查片段、model-gateway最小契约/定向测试 | 新真实发布严格pin；推理原子绑定；旧快照盘点/不静默改写 |
| A2 资源挂载 | 新Runtime/Console resource_mounts模块、Runtime0016资源表迁移、AgentBuilder及独立helpers/tests | 独立授权目录、immutable版本、保存/发布/运行重验和实际内容消费 |
| B 上下文 | context/metering与assembler分区信息、定向tests/报告 | 实际payload来源、estimated/unknown标签、预算执行前拒绝；工件恢复契约盘点 |
| 主agent | runner/main/Console保存发布接线、runtime_client、SDK/API导出、全局计划/清单/候选与验收 | 契约协调、原型接线、独立审查调度、固定候选构建/冷启动/核心流程复现 |

本批不改R0–R9路线。接口先固定，作者定向测试；稳定后交叉只读审查，修复再由主agent统一组合回归，不重复全仓跑测。迁移链本批Runtime0015→0016资源→0017快照revision，Console0009→0010_agent_revision；未新增Console资源目录表，复用Runtime授权源。共享入口不得并行改写。


本批独立审查已执行：上下文作者审查模型及两端发布CAS；资源作者审查上下文并修复初始消息伪造/工件读回来源，再由主agent独立核对事件来源、按Run隔离及实际请求接线。作者定向回归、主agent集中组合和固定候选复现分层记录；未将作者自测冒充独立审查，也未重复启动整个R3/R5。


## R2执行约束本批（2026-11-06）

沿用主agent＋最多3子agent，R0–R9不变：A并发模块与事务竞争、B严格Schema屏障、C分区预算契约/配置组件。主agent独占AgentBuilder/RunOutcome/ContextMeter/Console和Runtime共享入口/DB0018/SDK/全局文档，作者编辑runner仅B负责输出局部、主agent负责persist_run/安全预算元数据。作者互相独立审查，组合测试和固定候选由主agent统筹。A后续补工作台/A2A/合成评测已知拒绝回执，不扩大⑤正式质量链。

交付均为未提交工作区候选；分轨报告`docs/status/r2-execution-concurrency.md`、`r2-execution-output-schema-20261106.md`、`r2-execution-budget-ui.md`；统一验收`r2-execution-acceptance-20261106.md`。旧失败与历史基线保留，不以总测试数替代原型功能验收。
