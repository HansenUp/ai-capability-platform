# R2 执行强约束：严格输出 Schema 作者交付

日期：2026-11-06。本批仅本地合成实现与验证，保留 R0–R9 路线；未调用真实或付费模型，未部署生产、提交或推送。全局结论由主 agent 组合验收决定。

## 原型与契约

对应 console.builder.02（人设/输出契约）、console.agents.06（高级约束）、console.debug.01（输出展示）。`config.output_schema` 不存在时兼容旧行为；存在即严格校验，`null`、空对象、无效或不支持关键字不会退回无限制。

共享配置解析位于 `packages/contract/src/ai_contract/output_schema.py`，Console 保存与 Runtime 发布/执行复用。ai-contract 显式新增 `jsonschema>=4.18,<5` 依赖，当前本地已安装 4.26.0；未联网安装。

支持 Draft 2020-12 的有界非递归子集：显式 type/type union、properties/required/additionalProperties:false、items、enum/const、数值范围/multipleOf、字符串长度、数组/对象数量范围、title/description。每个 object 必须禁止额外属性，每个 array 必须声明 items。拒绝引用、正则、format、组合关键字及其他未知关键字，避免未知语义被静默忽略。Schema 最大32KiB、嵌套12、节点256。

最终 JSON 最大256KiB、深度32、值节点10000，拒绝重复对象key、非有限数、Markdown围栏、拼接JSON、类型/范围/字段不合格。固定摘要绑定冻结Schema，不在错误消息中展示实例原文。

## 服务端屏障

`runtime/output_schema.py` 的 guard_turn 在原 runner 消费之前缓冲整轮，直到收到 Done 后才释放已验证文本。最终轮必须恰有一次 Usage，且以 end_turn 结束；max_tokens 即使已有合法JSON也失败。缺失/重复 Usage、缺失 Done、Usage 后继续输出、事件洪泛、适配器异常均拒绝；不补造用量。已报告的真实 Usage 在失败时保留。

工具轮不校验最终JSON，但必须符合工具回合协议；丢弃解释性Text/Thinking，仅在整轮准入后释放工具调用/用量/Done，再由原有 Gate 执行工具。最终轮仍必须验证。先前已执行工具不因最终输出失败而回滚，不将Schema当高风险工具审批。运行过程中取消会保留已报告用量并标记 cancelled，不误报Schema passed。

严格模式不输出原始Thinking。无效输出不进入SSE、MODEL_RESPONSE.text、可重建历史或模型Trace；只保留通用错误、实际用量和Schema摘要/状态。失败/取消不运行 post_model 或摘要 hook。自循环 native Harness 无法由平台保证内部交付，发布/执行均应拒绝；本模块提供 validate_harness，入口由主 agent 集成。

MODEL_REQUEST 记录Schema摘要与边界，MODEL_RESPONSE 状态区分 passed、failed、cancelled、tool_turn。旧损坏快照在执行最早处失败，模型调用次数为0。真实模型必须遵守已有不可变版本发布约束，本批正向用例使用明确 model-free 的脚本Mock。

没有自动把Schema加入系统提示词或网关response_format，因此人设应要求与Schema匹配的JSON；这是输出验证屏障，不代表provider原生结构化解码。本地验证不证明真实provider输出成功率。

## 验证

- 新增 `services/runtime/tests/test_r2_output_schema.py`：最终47项通过，1项既有TestClient弃用warning；2.38秒。覆盖配置、类型/数值/多余字段、JSON歧义、截断、大小/深度、SSE交付屏障、协议异常、真实Run失败/成功、ledger/trace不泄漏、用量保留、取消不误绿、两轮工具链、native拒绝、旧损坏快照模型前拒绝、事件洪泛及失败不执行post_model。
- 与既有 `test_runner_stop_reasons.py`、`test_s5_hooks.py` 的受影响组合：117通过、1项既有warning（组合时新增专项为45项，后续又补2项；不能重复累加为覆盖数）。
- mypy：共享配置模块及Runtime屏障2个模块通过。
- Ruff：新增共享配置、Runtime屏障与专项测试通过。runner共享入口排序由主 agent 最终统一验证。

首轮专项36通过/4失败，原因是测试引用了错误tracing模块及事件名使用下划线而非点分隔，修正测试后通过；没有降低Schema、状态或保密断言。主集成另需保存/发布入口拒绝和前端浏览器交互验收。

## 独立审查反馈

对预算UI做只读审查：跨字段invalid持久保留；AgentBuilder在身份切换/加载通过constraintsEpoch重建组件；数值上限与服务端一致。建议检查高级JSON加载的嵌套/未知预算键，使其立即显示无效；Schema帮助补充每个object需additionalProperties:false、array需items及显式type。未修改其他作者UI文件。
