# R2质量报告与发布闸门：E交付

日期：2026-11-06。范围：本机合成、模型自由、公开纯文本、固定精确文本规则；不是通用语义评测、生产质量或全部安全红线验收。

## 实现

- `runtime/quality/report.py`：每次读取重新核对冻结数据集、候选配置/执行摘要、规则与服务端阈值策略，复用D的权威Run/事件重算，固定分母。缺失、取消、部分失败、快照改变、策略改变不能通过；原UNKNOWN仅在所有权威子Run可完整证明已完成时消解，不重新执行。
- `api/quality_reports.py`：用户报告owner-only；管理摘要要求同租户管理员，仅返回版本/摘要/统计，不返回owner、来源/子Run、case、数据集ID或正文。用户与管理路由分开挂载。
- `console_api/quality_gate.py`：只从Runtime管理摘要验证quality引用，不接受pass flag，不返回未验证统计；验证来源、版本、配置、规则策略摘要、完整分母、有限数值和门槛。
- `check_release(session, agent, reference)`在调用方事务中重新读取并判断，不接收客户端评分JSON。共享main/admin/eval_gate接线由主agent实施。

## 验证

- Runtime专项：` .venv/bin/python -m pytest services/runtime/tests/test_r2_quality_report.py -q`，18通过，1条既有Starlette弃用warning。使用正式0019迁移、受信测试数据集和D实际执行的模型自由子Run，未用伪造passed字段代替执行。覆盖owner/tenant/admin边界、数据/输出/事件缺口/快照/策略变化、取消/部分失败、动态授权撤销、无报告、非法策略。
- Console专项：`.venv/bin/python -m pytest services/console-api/tests/test_r2_quality_gate.py -q`，25通过。覆盖完整可信摘要、身份/版本摘要不符、非十六进制摘要、bool/NaN/超大整数/缺项、未知状态、策略篡改、无效引用和源不可用。
- 五个源码/测试文件Ruff通过；三个生产模块mypy通过。
- 初轮Runtime18项中2项失败：测试预期写成0工具，但正式组装自动注入read_artifact元工具。修正测试预期为1工具后18项全部通过；评分算法与生产逻辑未放宽。

## 保留边界

质量策略由服务端QUALITY_MIN_ITEMS/QUALITY_MIN_PASS_RATE（回退EVAL_*，默认30/0.8）决定，绑定摘要变化会使旧报告失效。正式业务模型、语义评分、多成员数据集与任意业务秘密DLP未建设。管理服务身份不能证明owner当前IdP分组/角色成员资格：若Agent ACL仅靠group/role授予、没有显式owner allowlist，管理报告拒绝资格；不伪装终端用户。该限制与所需后续权威身份查询明确保留。

这是作者定向验收；独立审查与跨模块组合验收由主agent组织。未提交/推送、未接真实业务或付费模型、未部署生产。
