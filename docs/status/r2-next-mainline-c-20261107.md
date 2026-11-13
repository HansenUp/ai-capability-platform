# C：Console正式质量异常出口（2026-11-07）

范围：R2发布前质量读取/机器检查异常出口，对应console.release.01、console.release.05；本地定向验证，不代表真实UI或R2全量验收。

## 发现与修复

用户从发布页读取正式质量报告，或发布前重算质量时，Console调用`quality_gate.evaluate`读取Runtime报告。原实现存在两类未处理异常：

1. HTTP 200但正文为非法JSON、null、数字、字符串或非对象数组时，真实`runtime_client.call`的JSON解析/对象转换抛ValueError或TypeError，穿透为500，无法返回既有“质量源不可用”出口。
2. JSON对象内policy.scope是数组或对象，即使报告摘要自洽，集合成员判断仍抛TypeError，无法返回“政策不支持”的阻断状态。

只修改`services/console-api/src/console_api/quality_gate.py`：对调用边界的RuntimeSyncError/ValueError/TypeError统一返回unavailable；集合判断前检查scope为字符串，结构类型非法返回blocked。所有异常结果都不披露通过数/总数/通过率，不授予发布资格，不降低已有质量门槛，也不增加重试或写操作。

`agent_preflight.py`未修改；未修改main.py、Runtime客户端、迁移、SDK或共享清单。

## 验证

新增`services/console-api/tests/test_r2_next_mainline_console.py`，使用真实Runtime HTTP客户端及httpx.MockTransport，不直接mock被测校验逻辑：5类坏正文、3类坏scope、1个合法报告兼容对照。每例核对只发一次GET，异常不返回部分统计。

修复前新增9例：8失败/1通过，失败均为上述解析或unhashable异常。修复后执行：

```sh
.venv/bin/python -m pytest services/console-api/tests/test_r2_next_mainline_console.py services/console-api/tests/test_r2_quality_gate.py services/console-api/tests/test_r2_governed_quality_gate.py services/console-api/tests/test_r2_source_quality_gate.py services/console-api/tests/test_r2_local_generation_gate.py -q
```

结果：82 passed in 1.31s。包括新9例与原正式/受控重放/来源/独立生成质量兼容专项，范围重叠不与其他批次相加。

```sh
.venv/bin/ruff check services/console-api/tests/test_r2_next_mainline_console.py services/console-api/src/console_api/quality_gate.py
```

结果：All checks passed。

## 边界

本交付验证HTTP替身条件下的Console真实客户端与闸门函数，不声称真实Runtime/UI整链已验；最终整链和固定候选验收由主agent集中执行。本地合成范围，未启动外部服务、未调用付费模型、未提交推送。多轮/多工具及完整Agent Builder仍按后续计划处理。

## 集中组合后的测试隔离修正

父agent集中组合发现本测试的清理将全局Runtime transport设为None，污染session夹具，导致后续独立发布测试502；原失败记录保留在`docs/evidence/r2-next-mainline-20261107/console-targeted-final.log`。现仅将测试helper改用`pytest.MonkeyPatch.context()`临时替换transport/token，退出自动恢复调用前值。生产修复不变。

按“本文件9例 → 独立验收5例”顺序复验：14 passed，1既有Starlette弃用warning（1.12s）；Ruff通过。本修复仅覆盖正式质量闸门的具体解析/类型异常，不等于通用Runtime客户端已全面加固。
