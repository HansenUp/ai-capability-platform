# C：正式版本化评测集

2026-11-06。工作区候选，未提交/推送；仅本地合成范围。

## 实现范围

- `services/runtime/src/runtime/quality/datasets.py`：独立于fixture的正式Base模型、同tenant+subject+Agent私有访问、不可变capture加载、冻结摘要、数据库CAS和幂等记录。
- `services/runtime/src/runtime/api/quality_datasets.py`：创建/编辑/冻结/本人列表/读取；新增只读幂等回执`GET /v1/quality/datasets/requests/{request_id}?action=create|edit|freeze`，支持未知结果先核对，不重发。
- `services/runtime/tests/test_r2_quality_datasets.py`：签名用户、对象边界、CAS竞争、幂等竞争及私密错误定向测试。

共享main/迁移/common均由主agent维护。测试不create_table，依赖主agent0019真实迁移冷启动。

## 契约

DatasetView为dataset_id/agent_id/owner/state/revision/name/capture_ids/dataset_digest/created_at。草稿可为空；冻结要求1..100个不同的本人同Agent capture；已冻结不可改，须新建数据集。冻结cases按capture_id稳定排序，包括case_id/capture_id/capture_digest/source_digest/input/expected_output/redaction_policy_version；摘要绑定schema_version、tenant、owner、Agent、完整cases及`quality-exact-text-v1`规则版本。

只持久化B已确认capture中的清洗字段，不从浏览器接收样例文本或租户/owner。缺expected_output的样例允许保留，但不能在D/E获得发布资格。数据集不绑定候选版本，便于跨候选比较。每个写操作在同事务记录不含文本的审计。

幂等键按tenant+subject+action+request_id隔离，同键异payload拒绝；CAS使用SQL条件update，写竞争只有一方成功；重复创建发生唯一键冲突时整事务回滚后读取原回执，不留孤儿数据集。读取与重试仍重验当前Agent授权。

## 定向验证

- `.venv/bin/ruff check services/runtime/src/runtime/quality/datasets.py services/runtime/src/runtime/api/quality_datasets.py services/runtime/tests/test_r2_quality_datasets.py`：通过。
- `.venv/bin/mypy services/runtime/src/runtime/quality/datasets.py services/runtime/src/runtime/api/quality_datasets.py`：2模块通过（首次发现rowcount类型问题后改为CursorResult显式类型）。
- `.venv/bin/pytest -q services/runtime/tests/test_r2_quality_datasets.py`：新增回执接口前9项通过、1项第三方warning；涵盖迁移建表后的持久化、跨主体/租户/来源拒绝、冻结不可变、操作幂等、CAS单赢家、重复并发创建无孤儿、撤权重试拒绝、422不回显。
- 新增只读回执专项后的10项复跑曾被B模块`quality_capture.py`非UTF8/null字节阻断（收集/初始化错误），已通知作者修复，不能将此轮写成通过；B作者修复后再次运行：10项通过、1项第三方warning，生产2模块mypy通过（本批最终定向结果）。

测试中C专属测试文件一次追加产生非UTF8字节，已重写该追加段并通过后续9项测试；此为文件写入异常，不是业务断言绕过。

## 保留差异

本批仅本人私有数据集，不包含共享成员管理、导入任意外部样例或通用DLP；受限来源策略由B负责。D/E真实Run回归与发布闸门、F前端及主agent组合验收单独计证，不以C专项通过宣称R2/39项全部完成。未做外部数据库、生产或真实业务验证。
