# G：RAG事实与语义质量独立安全复验（2026-11-06）

结论：本角色strict实际模型11/11通过、0跳过、1项已知Starlette弃用warning，249.50秒。证据docs/evidence/r2-rag-faithfulness-20261106/g-security-final.log。只读检查生产实现，仅拥有test_r2_rag_faithfulness_security.py及本报告；未创建子agent、未提交推送。

主线未偏离：检查对象为生成答案事实/引用/语义证据能否安全进入捕获、冻结、实际子Run、报告和发布闸门。后端Agent行作为隔离夹具初始化，业务执行走真实HTTP/runner/NLI/Embedding/Qwen；这些后端专项不冒充产品UI闭环，统一UI与固定候选由父agent验收。

## 实际检查

- 8项真实语义反例：同数字否定、错引用、合取夹带未支持内容、显式多意图，及H发现的任意中文设备名错关系、同主题来源量冲突、无连接词多意图、回答缺失问题主体。全部failed或unknown，不通过。H原始误放由父修复后，新进程原样检查；未降低模型阈值。
- NLI暖cache后缺模型、私有复制ONNX同大小字节篡改、运行库版本漂移均拒绝；恢复后原模型仍通过完整性核验。模型文件只复制至pytest私有目录，finally移除故障副本，原权重未写入。
- 新合成文档、固定神经索引、显式strict Agent真实生成并捕获正例；另实际生成unsupported target问题并捕获unknown。两项冻结后执行真实子Run，1项通过、1项不通过，总通过率0.5满足特设全局阈值0.5，仍因FAITHFULNESS_CASES_NOT_ALL_PASSED阻断发布；内部check_release同样拒绝，不能用平均数稀释未知。
- 另建仅正例的冻结集/实际回归/报告，先确认可发布，再对capture.source_binding故障注入评测model_digest、policy_digest、reference_sha256、逐claim蕴含概率、支撑source_sha256。每种改动均使新数据集创建返回409，当前模型/来源重算不能被持久伪造分数替代。随后恢复原capture。
- 冻结reference答案篡改后报告拒绝发布；恢复后重新可通过。暖cache切换不存在的NLI根目录、Agent固定评测model digest漂移后报告均blocked，内部发布复验拒绝。
- 实际语义评测完成后再撤销文档授权：preview不返回expected_output或rag_evidence；报告不可发布，内部check_release拒绝。故障发生在真实评测返回后，未用成功替身替换模型输出。
- evaluation-model catalog不暴露本地模型绝对路径或JWT；仅临时源锁缺字段导致受控503，不泄漏临时目录。
- management_summary只保留事实评测聚合，不包含cases、capture ID或合成源正文。

## 已保留失败与修复边界

首轮7项为6通过/1失败（g-security-initial.log），原因是未知问句“设备的保修政策是什么？”使Qwen实际输出“设备的保修政策是30个月。”，没有引用，Run正确失败，尚未进入语义回归。g-unknown-query-generation.log保存真实对照：只给问题增加通用格式要求“请用一句话并引用资料编号回答。”后，模型实际输出“设备的保修政策是30个月。[1]”。最终测试使用该问法，未写入目标事实、未手工补答案/引用，依旧因无法识别问句目标而unknown。首次失败不计为语义成功。

H独立反例揭示的三类误放已由父agent修复，G随后新增原样回归和主体缺失变体，最终strict11通过。父typedparser原先将原子reference覆盖方向限定为2条，会拒绝合法多claim结果，G反馈后父调整为最多16条并核验双向target/matched claim摘要；G不跨作者编辑该前端文件。

本检查只证明固定本地模型/政策在这些有界反例与完整性边界下的行为，不是通用语义真值保证、生产准确率或所有命名/时态/多跳关系覆盖。有限问句、主体/关系守卫及冲突检测仍可能保守拒绝合法改写；unknown不授发布资格。完整R2与Console39整体状态不因本专项通过而转完成。

验证命令：RUNTIME_RAG_REQUIRE_SEMANTIC=1 RUNTIME_RAG_NEURAL=1 RUNTIME_RAG_GENERATIVE=1 RUNTIME_RAG_FAITHFULNESS=1 .venv/bin/python -m pytest services/runtime/tests/test_r2_rag_faithfulness_security.py -q。源码Ruff、py_compile及git diff --check通过。生产文件与模型本体未改，所有文件故障限定私有tmp，数据库故障限定测试夹具的合成库。
