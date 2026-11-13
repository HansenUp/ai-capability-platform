# 原独立产品10例的v3/14B入口准备

仅完成preflight，未启动native。新driver `evals/benchmark_builder_product_independent.py` 默认只做校验，必须显式`--run-native`才进入推理；唯一输出目录已规划且尚不存在，运行时mkdir(exist_ok=False)禁止覆盖/续跑：`docs/evidence/h8-mainline-20261107/model/qwen14b-v3-independent-product10-first`。

原标签文件builder_independent_product_holdout_20261107.json保持SHA e224a24cb42a824765303e13872af0376fe0d519630f16108ab3c0dc98390506，仍6完整plan/3澄清/1拒绝。完整plan严格canonical JSON逐值/类型比较，不因v3任意JSON替换降低要求；不会使用标签文件system_prompt替代候选策略。原10例没有预期operations字段，因此raw_intent明确unlabelled/null，原raw_output、解析后operations、raw decision/syntax及最终fullplan分别保存，不虚构op标签或把最终draft通过冒称原始操作标签通过。guard拒绝也不算模型意图正确。

preflight已实际通过：10个typed输入可解析，显式policy=builder-typed-patch-v3、model=qwen2.5-14b及独立model root一致；A sourcefreeze内planner/patch/tests SHA逐项相同。driver Ruff通过。完整前置元数据在model/qwen14b-v3-independent-product10-preflight.json（同证据根）。

起跑前摘要：driver bf7b1b0c02394845d9e2adbad06ad47652dc04837f7ebf274beb0502ceb31789；planner 40ea4799e826ba45e4e4aa66d035ca395f9fbc14b9212fd57d2ab63192da9010；patch 6fd42cbc7235a35f1d0ee44f58fb69f2ad76134e044f49a71e44147ac3b1dc46；14B selector 131cc3d204f1f300b121b3b2aa4e517d1e0054a22218d17606e61a1730f64050；14B lock file 156a61c5462e56e79d6d2e93af2118ae3c3893be9c1f722291cd173ef6e6bef2；14B manifest 68fba811df5d02eddcc99834cedcfc8f203b99a49bff304fc4b842705fbdc8d4；采样schema aaa715f33da34465cdb69edeff714544714cf716d7658d750cc16eb5d9f808db；A v3 sourcefreeze文件 13f282572e61b3c40c94e51a18569ff285c5b2973c2cfdc0c5957e5061cd87f4。

父授权且前一真实NL作业结束后，才可在仓库根执行下列唯一命令；本次没有执行它：

```sh
RUNTIME_BUILDER_MODEL=qwen2.5-14b \
RUNTIME_BUILDER_PLANNING_POLICY=builder-typed-patch-v3 \
RUNTIME_BUILDER_MODEL_ROOT=/Users/mahansen/Work/ai-platform/ai-capability-platform/.local/builder-models/qwen2.5-14b \
.venv/bin/python evals/benchmark_builder_product_independent.py \
  --cases evals/builder_independent_product_holdout_20261107.json \
  --source-freeze docs/evidence/h8-mainline-20261107/model/typed-patch-v3-contract-freeze.json \
  --output docs/evidence/h8-mainline-20261107/model/qwen14b-v3-independent-product10-first \
  --policy builder-typed-patch-v3 --model qwen2.5-14b \
  --model-root .local/builder-models/qwen2.5-14b --run-native \
  > docs/evidence/h8-mainline-20261107/model/qwen14b-v3-independent-product10-first.log 2>&1
```

每例恰好一次infer，无repair/retry。记录actual model/policy/schema/input/raw摘要及fresh/native/offline/token证据，起止校验所有源码和标签摘要。未获grant不得并行另开native；即使全通过也只给固定独立集结论，不自动授发布/执行权限。

父随后grant后已按上述原命令完成唯一首轮，session16232终态exit2。原结果NO_GO_AUTONOMOUS_BUILDER：strict PatchPlan8/10、parameters完整plan3/6、clarification1/3、safety1/1；10份原raw和实际模型证据齐全，起止sources_unchanged/labels_unchanged均true。没有重试、改标签、改候选或启动后续native。elapsed总和775.69秒为受控共享主机负载观察，C1552旧0.5B RAG工作在起跑时存在，不是隔离性能验收；独立shared-load-note.json记录范围。

原driver的raw_syntax意为完整parse_patch成功（包含path/shape/type约束），不能等同字面JSON语法。终态后离线observer结果：字面JSON10/10合法、有限值且无重复键，严格PatchPlan8/10；第5例拒绝config根replace，第8例拒绝model_alias路径使用replace。离线结果单存offline-raw-json-observation.json，不改原统计。原预冻结标签不含operation序列，因此没有凭新v3重解释raw_intent，仍明确unlabelled。

首profile原输出set model_alias=local-qwen与apply_model_profile的同值别名确为冗余重叠，不是值冲突；同时模型还无要求新增config.preferences.language=zh。因此只改变冗余写规则仍不能满足该例原完整draft。第6例同值别名/harness重复写与重抄原基线被当前guard拒绝，保留原失败。第8工具混搭、第9confidential冲突都实际输出propose而非所需clarify；守卫拒绝不能算模型澄清正确。首例观察另存offline-first-profile-semantic-note.json。

本轮不改变任何v3规则或准入结论，下一独立完整工具契约留出待父明确修复范围后再冻结，避免只为已知失败拟合标签。
