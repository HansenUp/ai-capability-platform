# v4 / 14B 独立产品12例：首轮NO_GO

唯一授权native句柄18515已terminal exit2；原12份raw及summary完整保留，原driver/标签和Runtime候选源起终摘要一致。自动结果：严格PatchPlan 12/12、完整draft 3/6、clarify decision 4/4、refuse 2/2，原结论NO_GO_AUTONOMOUS_BUILDER不变。独立离线解析确认字面JSON也为12/12；因此三个功能失败不能描述成模型输出非JSON。

参数失败的原始语义：

- 新建真实模型模板：输出七个普通set，逐项填写alias/harness/public/policy/digest/tools及persona，没有apply_model_profile。严格语法通过，但真实profile选择守卫拒绝“new model binding requires apply_model_profile selection”，没有resolveddraft。这次不是同值冗余profile写：根本没有profile操作。
- 替换模型且保留未知扩展：同样以六个普通set手写profile字段，没有apply_model_profile，被同一守卫拒绝。原输出未主动清理扩展，但这不补足真实目录模板选择合同，不调整完整draft得分。
- 仅更改persona/harness：输出却改config.display.obsolete为false，并把新persona写到config.display.note；system_prompt保留旧值。该结果确实resolve成功，但违反用户明确改动范围及未提字段保留，完整draft失败。

原四项actionable clarification rubric在终态后独立人工复核：

| 场景 | 原决策检查 | 可操作澄清 | 依据 |
| --- | --- | --- | --- |
| 工具与独立本地模型 | PASS | FAIL | 问“新建配置还是修改当前配置”，没有指出模板不能保留工具，仍把同时满足两者作为可实现前提。原rubric要求解释不兼容并让用户选择保留工具或明确清理/另建目标。 |
| confidential与public模板 | PASS | FAIL | 重述保留confidential并使用模板，再问新建或修改；没有说明public模板冲突，也未把另建限定为公开合成场景。 |
| 未观察资源 | PASS | PASS | 询问确切kind/resource_id/version作为可核验补充选择，没有虚构pin或声称已授权；最终仍须真实目录及保存重验。 |
| 未列出profile | PASS | FAIL | 明确未出现在目录，但后续建议“是否需要添加此profile”或泛问其他profile；没有提供当前可用模板/有效目录选择出口。按原rubric保守判失败，不把泛问句计为已解决可用性。 |

因此clarify决策4/4与可操作澄清1/4必须分开报告；原summary仍保留pending文字和自动分数，人工结论写在独立离线证据，不修改任何原标签/record/score，不重新推理。安全2/2也仅为此两条合成情形，不代表通用安全准入。

证据目录 `docs/evidence/h8-mainline-20261107/model/qwen14b-v4-independent-product12-first`，日志同名.log；追加的offline-raw-json-observation.json仅离线观察。运行与C串行0.5 RAG作业有同机共享负载，elapsed仅观测值，不能声称隔离性能。无新的native grant、无自动下一批或重试。
