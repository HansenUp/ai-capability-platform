# R2剩余23项：本地可完成缺口批

用户已要求八子agent、三个子槽滚动实施后统一集成验收。仅R2/本地合成；不生产/真实业务/付费/通知/提交推送。输入为上批1176文件固定候选，不继承其测试为本批通过。

| 角色 | 交付 | 唯一产品文件边界 |
|---|---|---|
| A | 23项分解与缺口矩阵、后独审B/E/G | 仅A报告与本批coverage JSON |
| B | 预算/并发高级编辑与可访问滑杆，非法原文不丢 | AgentConfig及执行约束专属组件/helpers/tests |
| C | Agent实际写的安全结构化before/after审计 | Console main的Agent写及_audit局部、新audit_snapshots及tests |
| D | Run可信状态/模式/耗时/Usage展示、检查点与定时边界 | Runs.vue及独立run helpers/tests |
| E | 模型不可变pin显式配置/锁定摘要，复用保存校验 | 新ModelVersionConfig组件/helpers/tests；Builder接线主agent |
| F | 调试实际上下文分区/未知/耗时层次 | Chat.vue及独立ContextUsageSummary/helpers/tests |
| G | 生命周期真实配置检查/质量回归证据入口与缺失阻断 | AgentLifecycle.vue及独立release helpers/tests |
| H | 独立权限/异常对抗、实际浏览器/截图审查 | 新H测试/报告，不写产品 |

调度首批A/B/C；A释放后D，再E/F/G/H依依赖滚动，最多3子agent活跃。作者仅定向单元/类型检查，主agent负责共享Builder接线、API/SDK必要变更、清单、合成服务、浏览器与全量/固定候选验收；不允许文件重叠。A/H独审后问题退回原作者；主agent统一集成。

优先agents04/06、builder03、debug03/04、runs01、audit02、release01/05中可用现有真实契约完成的配置/读回/审计/交互。组织树/正式IdP、真实厂商证明、精确成本、共享工件与生产调度等保留外部依赖；部分要求可消减，不凭新增控件将整条升级完成。181编号及原型原件不变，23项本批映射逐条列结果与剩余差异。

验收：真实后端单元/权限与浏览器HTTP契约分开记证；正常/空/拒绝/非法/超时/未知/撤权、键盘与1440/390明确覆盖范围。所有最终源码冻结，候选迁移冷启动/核心/SDK及双端类型构建复现；失败日志保留，不用旧全量替代本批。
