# B：R2原始质量来源输入完整性修复

日期：2026-11-07（Asia/Shanghai）。状态：作者定向实现及回归通过，最终整链/固定候选验收归父Agent；不代表R2整体完成。

## 发现与主线影响

核对交互与合成写重放发现：`quality/source_contracts.py::original_source`重读原始Run及输入正文、事件序列和source HMAC，但未检查`RunInput.fingerprint`是否仍对应正文。回归子Run已有此检查，原始来源遗漏。

通过真实签名HTTP交互Run → 提供答案/恢复 → 显式固化冻结 → 实际新子Run回归 → 获取质量报告复现。仅将原始RunInput指纹改为全零、正文和事件保持不变，修复前报告仍`publish_eligible=true / verified_count=1`。新增专项在该断言处真实失败（1 failed，3.81s），不是基于推断的缺陷。本问题属于账本完整性异常时的保守质量治理，不意味着普通用户拥有修改数据库的能力。

## 修改

- `services/runtime/src/runtime/quality/source_contracts.py`：导入既有`message_hash`，原始来源复核时核验输入指纹，异常沿原有409/来源不可验证路径进入blocked报告。
- `services/runtime/tests/test_r2_next_mainline_runtime.py`：保留实际交互创建、显式固化、新回归；损坏原始输入指纹后报告必须不可发布且verified_count=0，已有报告引用也不能放量（409）；恢复原指纹后报告重新可用。

没有新状态机、阈值下降、权限放宽或静默补跑。修复复用公共来源重验函数，也覆盖工具/附件及合成写等调用该函数的已有来源链；本次新增攻击场景仅以交互路径真实验证，不把它宣称所有来源组合全量验收。

## 定向验证

命令：`.venv/bin/pytest -q services/runtime/tests/test_r2_next_mainline_runtime.py services/runtime/tests/test_r2_governed_replay_quality.py services/runtime/tests/test_r2_governed_replay_security.py`

结果：20 passed，1既有Starlette/AnyIO弃用warning，30.65s。覆盖新来源完整性出口及已有新审批、未知结果不重投、来源/授权变更阻断和受限读写回归。

`.venv/bin/ruff check services/runtime/src/runtime/quality/source_contracts.py services/runtime/tests/test_r2_next_mainline_runtime.py`：通过。

关联原型主线：console.debug评测固化、console.release质量发布门槛；原型181编号及39项16有界/23部分统计不变。未起外部长服务、未接真实业务/付费模型、未提交推送。测试使用既有临时SQLite/TestClient夹具；未新增后台服务或长期资源。
