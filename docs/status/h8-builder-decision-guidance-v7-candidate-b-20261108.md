# V7决策说明候选：未接线

独立新模块builder_decision_guidance_v7.py组合未变的V6 SYSTEM_INSTRUCTIONS，新增通用决策边界：本轮所需信息与真实候选足够且兼容时直接propose；生成待确认提案本身不是保存/执行，不再把平台后续人类确认误作生成前重复确认。只有影响草稿内容的真实缺参、选择歧义或不兼容才clarify，并说明具体当前出口；保持keep、字面值、null/remove、权限与模板约束，不能靠猜测/清理/降级换取成功。

没有读取A14标签、改旧需求/失败、编写词句镜像测试、修改schema/compiler/projection、Runtime接线或模型推理。仅Ruff通过及导入后计算真实候选摘要，不以提示文本存在证明模型能力。

冻结docs/evidence/h8-mainline-20261107/model/decision-guidance-v7-candidate-freeze-first.json：policy builder-declarative-intent-v7，guidance版本builder-proposal-decision-guidance-v1；源96b66dc4…，完整组合system SHA3ccb514d…，增量说明SHAd25173b3…。V6模块仍e8808e26…、旧短system仍0b448e5d…、schemaTemplateHash仍2e633a5e…；Console query源未改。须root独审后另授权接线与真实产品首轮，当前不宣称修复已被模型验证。
