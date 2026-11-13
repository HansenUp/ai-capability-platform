# R2模型约束兼容夹具收口（2026-11-06）

目标：保持新发布的真实模型版本约束，修复旧合成测试没有声明模型路径/版本的夹具，不通过全局legacy开关或把真实LiteLLM伪装Mock来恢复通过。

关联原型：`console.agents.02`模型/版本、Console发布前置检查、`model.version`最小支撑契约。仍非完整R5，也不代表真实模型供应商接入完成。

## 代码与步骤

- `test_s6_multimodal.py`保留**真实LiteLLMHarness实例及真实run_turn路径**，仍以独立注册别名测试。增加PinFixture(default-chat解析为synthetic/vision-model-v1)、原子guard元数据和显式`config.model_versions`。实例调用与发布/复验使用同一注入客户端，monkeypatch按用例还原；不修改原图片data URL、引用日志、归属403、类型/大小/视觉400断言。
- `_vision_agent`显式接收monkeypatch；调用它的多模态用例和s6上下文图片计量用例同步传入，避免全局客户端泄漏。
- `test_s6_integration.py`实际goose未allowlist的明确拒绝断言保留。allowlist通过后，原stdio路径仍无可继承原子模型pin，所以新约束应继续409，并明确断言atomic model-pin原因；不再把旧200当作合法正向。实际stdio没有被改成Mock。
- 主agent的生产修复：按registry实际adapter实例识别可信LiteLLMHarness pin路径，允许其注册别名；其他无继承模型路径仍unsupported。模型版本gate移到既有能力/风险/allowlist gate之后、提交之前，既保留高风险原因说明，也不绕过任何发布约束。
- `test_runtime_review_fixes.py`、`test_s2_audit_secrets_cache.py`、`test_s8_runtime.py`无需改断言。它们共享的ScriptedHarness由其他分轨显式继承MockHarness，并保留原run_turn/capabilities/interrupt等wrapper方法；该合成脚本不执行模型。

操作顺序：先发布带pin的视觉Agent→真实适配器读取附件→请求层携带原子版本→验证图片引用/日志/权限/未知媒体Token；另对实际goose分别验证未allowlist拒绝、allowlist后模型路径拒绝。

## 验证

```text
.venv/bin/python -m pytest 
 services/runtime/tests/test_runtime_review_fixes.py
 services/runtime/tests/test_s2_audit_secrets_cache.py
 services/runtime/tests/test_s6_integration.py
 services/runtime/tests/test_s6_multimodal.py
 services/runtime/tests/test_s8_runtime.py -q
```

**77 passed，0 failed，1条既有Starlette弃用warning，8.85秒。** 目标2文件Ruff/format和diff检查通过。日志与本次夹具源码摘要在`docs/evidence/r2-next-model-compatibility-20261106/`。

边界：此为本机合成模型协议/适配器/图片/鉴权及控制流回归，未运行任何真实/付费模型、未部署stdio进程或网关。生产源由主agent修改，最终组合回归/源码固定以主agent候选验收为准；本报告不把77项与其他重叠测试累计为整体覆盖率。
