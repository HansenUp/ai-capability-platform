# E：R2恢复出口独立集成审查

日期：2026-11-07。范围：草稿对账共享合同、两个编辑入口、通用质量取消及取消时的操作账本。仅新增独立测试和本报告，未修改生产代码/全局状态，未启动长期服务或提交推送。

## 独立发现与修复复验

1. **Run已取消不代表写操作已终结。** messages.cancel只迁移Run状态并删除凭据，不会把ToolOperation.executing/unknown变成终态。原质量取消循环对canceled Run直接跳过，可能把父回归标CANCELLED并放开新回归。新增独立2例通过实际HTTP生成子Run，再注入账本异常，分别使operation executing/unknown、Run canceled、父UNKNOWN，修复前2例真实失败；B按run_id检查操作账本后原样2例通过。测试是故障账本注入，不冒称执行过真实业务写操作。
2. **初查后出现的新operation不能被旧观察忽略。** 新增受控交错：在父取消已完成初次operation查询后、实际messages.cancel之前插入unknown operation，再执行真正Run取消。原响应仍CANCELLED，独立反例1例真实失败。父要求B最终归并事务重新读取所有当前child的operation，非executed/failed保持CANCEL_REQUESTED；原样复验后3例全部通过。新请求仍409，Run不增加，原操作状态不被重写。
3. A的取消入口不再依赖write rows，同时保留EXECUTING/UNKNOWN/CANCEL_REQUESTED/STOPPED_PARTIAL的显式取消、当前权限和确认；已完成等状态不会显示通用取消。写审批/继续卡片仍独立。
4. C的冻结原请求与回读快照均隔离后续对象修改；身份/目标/完整内容/revision验证保持。两个编辑入口的显式ACK会重新GET，不采用先前matched结果；草稿POST409与跨服务发布409分别处理，后者仍不能当作确定无效果。

## 新增测试与结果

- `apps/console-web/tests/draft-save-recovery-independent.test.mjs`：5例。覆盖首次matched不能授权远端变化后的ACK、后续本地编辑不能改原请求或读回基线、较早revision拒绝、合法no-op、重复/外租户/旧主体拒绝、legacy省略expected_revision不解锁。与C原13例组合18 passed（`/tmp/r2-continuation-e-unit.log`），不与父统计重复相加。
- `services/runtime/tests/test_r2_mainline_continuation_independent.py`：3例。含2个已canceled但operation未终结状态及1个取消期间才出现operation。最终3 passed、1既有Starlette弃用warning（`/tmp/r2-continuation-e-runtime-verified.log`）；初次失败分别保留`runtime-initial.log`和`cancel-race-initial.log`前缀的对应`/tmp/r2-continuation-e-*`日志。Ruff与UTF8/NUL/AST通过。
- `apps/console-web/tests/browser/r2-mainline-continuation-independent.test.mjs`：2条HTTP替身页面契约，分别验证Builder/高级编辑先matched后远端改变，点击ACK必须再次GET并拒绝解除锁，保留编辑且不重投。父首次运行1通过/1脚本定位失败，Builder其他安全断言已通过，最后步骤按钮exact文本受空白影响；已改为`/1\s*基础信息/`。node语法检查通过，修后浏览器最终结果以父集中报告为准，本文不冒称已验通过。

新Python测试追加时曾出现非UTF8/NUL文件片段，完整重写后经AST/测试/Ruff确认正常，未涉及生产文件。

## 实际边界

显式采用当前精确匹配的草稿状态是恢复编辑基线，不证明原请求历史exactly-once；旧API省略CAS或旧响应无revision继续不授解除未知权限。失配/撤权/旧响应保留写锁，ACK前变化由独立页面契约覆盖。

取消会保留已有部分执行及未决操作，不授予发布资格，不把CANCELLED解释为无效果。最终operation重查证明该事务读时点的操作状态；本独审没有验证任意外部provider/原生执行器极迟派发的物理停止窗口，不可据此声称通用零迟到效果或完整R2收口。真实UI恢复、种子回归取消、原主线回归、固定候选、冷启动及构建由父统一验收。
