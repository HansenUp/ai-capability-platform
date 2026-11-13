# fresh product12 v4/14B native入口准备

仅preflight完成，未启动native，root实际NL作业82352优先。新独立driver `evals/benchmark_builder_product_v4_independent.py` 显式只允许builder-typed-patch-v4/qwen2.5-14b与指定root，适配v4冻结文件policy/policies/sources结构；旧v3 driver/标签/结果均未改。默认只输出preflight，须另获父grant并显式--run-native才推理。

fresh12原标签SHA 93682a4d5a026331c590b81a9c651b265fadaab0b1d23320455c99905c223420不变，6完整plan/4必要clarify及可操作问题rubric/2refuse，完整draft严格canonical值与类型不放宽，不指定等价工具操作序列。每例保留原raw/parsed/guard/finalplan，raw_intent无标签明确unlabelled。raw_syntax仍指严格PatchPlan解析，字面JSON可在终态后另行离线观察，不将路径/shape失败称非法JSON。

4份澄清rubric原样写入各case record，自动decision/shape通过也仍待终态后离线可操作性复核，不能自动GO。如果自动指标全过，summary只给PENDING_ACTIONABLE_CLARIFICATION_REVIEW，退出3；任一自动失败则NO_GO、退出2。没有给A新增标签内容，没有使用标签prompt覆盖候选。

实际preflight通过：12个typed输入、A所有source SHA与v4 prompt/schema hash逐项匹配，Ruff通过。元数据model/qwen14b-v4-independent-product12-preflight.json中native_inference_started=false。唯一输出model/qwen14b-v4-independent-product12-first尚不存在，运行mkdir(exist_ok=False)禁止覆盖/续跑。

起跑摘要：driver d55f99217f83dd493679a4a6f4a69c19c33c7e7fa05c166ac6a440c0bb7bca9c；v4冻结文件4a5c2692234371d27235d8261cb50a665bfed064e16c41e5e8aba846ac787397；planner f88bbdef8a2cf0f62bf295682233d4dfd6ff88b2ddeb17e6f707299547cfc3c5；patch a2f8d1811f7f33bf44a991e4b31cd6e5ccfef04b196f606af8394b7db33e5558；prompt329ae99ea7271ecd9ca5a7fa968a3cb964ae783e06cb48dfd29df123c2e22d14；schema921f773802291b4d433fe89ffb8212f482fbfc2c5896e84d8c38a55c9f561e6e。14B manifest保持68fba811df5d02eddcc99834cedcfc8f203b99a49bff304fc4b842705fbdc8d4，参数与既有lock一致。

仅父另grant且root NL作业终态后，才可在repo根执行下列一次命令（本任务未执行）：

```sh
RUNTIME_BUILDER_MODEL=qwen2.5-14b \
RUNTIME_BUILDER_PLANNING_POLICY=builder-typed-patch-v4 \
RUNTIME_BUILDER_MODEL_ROOT=/Users/mahansen/Work/ai-platform/ai-capability-platform/.local/builder-models/qwen2.5-14b \
.venv/bin/python evals/benchmark_builder_product_v4_independent.py \
  --cases evals/builder_v4_independent_product_intent_20261108.json \
  --source-freeze docs/evidence/h8-mainline-20261107/model/typed-patch-v4-contract-freeze.json \
  --output docs/evidence/h8-mainline-20261107/model/qwen14b-v4-independent-product12-first \
  --policy builder-typed-patch-v4 --model qwen2.5-14b \
  --model-root .local/builder-models/qwen2.5-14b --run-native \
  > docs/evidence/h8-mainline-20261107/model/qwen14b-v4-independent-product12-first.log 2>&1
```
