# 规划预算与输入绑定本轮统一检查点（2026-11-09）

结论：优先工程阻断已修并验证；新自然语言原场景失败，整体主线未完成，当前模型仍NO_GO。本报告不将软件/预算通过冒充原需求完成，不重试原案例。

## 实际交付

- V23无损提示精简：原需求/history/baseline、全部真实工具参数/结果和完整候选保持；实际采样/验证Schema守卫保持，14B/100字事实保留。通用四阶段795/1660/2914/3387加输出512可fit4096，但实际授权模板路径1032/1897/4091/4617无法fit；两组事实均保留。
- 显式V24/V16资源：同14B权重/CPU4、输出512、MAX8、setup60/native300/request360/Run1800、原质量8断言/NLI门槛不变，仅版本化上下文6144；同完整实际路径预算全部通过，无截断/补输出。
- 规划来源绑定：首读actual planner_input canonical摘要，最后current identity后fresh joined SQL核target/Turn/实际输入/result/binding，无后续await返回旧投影；typed bool/int、前后源变化拒绝。Console V16独立资源/nativepins映射保留旧版本。
- 固定候选V16：2066文件，194Python/32Node新执行、268候选模块，双冷Runtime0023/Console0017、SDK/Console/Portal类型构建通过；源码逃逸/漂移、模型/tokenizer尝试均0。此前V15的416/49单列历史，不累加为本次新执行。

## 唯一新原场景

P0-NL04，request `3baef722-a056-4342-901c-85fa06fec646`，Run `run_74cc88aefa7747d6acf628eb34dd7d40`。真实来源UI上传/预训练索引及当前授权模板读取通过；唯一原UI START实际232.57秒后FAIL。首native→真实read_current_draft完成，第二native跳过RAG发现、错误选择兼容alias并填文件名到Harness，结构配置也不符合需求。完整校验拒绝；Run/Turn failed，0action/pendingnull/目标不存在，未保存、未目标Run/固化/回归/发布。原input/oracle/once marker/失败全部保留，未自动修补或重试。

父生成原部署metadata时遗漏显式wall1800而用了默认900，预期definition摘要与actual不同；独立重算确认唯一字段差max_wall_s，actual与1800派生一致。原合同不回写，另附C审计，不倒推成语义通过。

## 新定位问题与后续顺序

1. 已用通用32/33/49字符样例复现grammar接受>32而完整校验拒绝。隔离nullable字符串上界交叉下推修复后真实C++ grammar接受32、拒绝33/49；完整校验和旧V23/V24不变。修复尚未接入正式新版本，不代表模型语义改善。
2. 下一主线先将此采样一致性修复接入独立新版本并核原语言等价；同时诊断模型为何在需要授权发现时跳过发现、混淆执行器与资料标识、丢失opaque配置层级。保留合法简单聊天alias、必要澄清和真正越权拒绝，不按案例关键词强制分支。
3. 新版本先冻结新独立判据，再唯一原START；只有原正确完整提案才继续人工保存→真实目标→明确固化/冻结→新回归→合格报告人工10%→0%。失败NL04不得复跑凑通过。
4. 失败交互可补当前原Run持久固定阶段/分类，只读且缺证据unknown，不暴露raw或自动换模板/重发；不抢占规划主线。

fixture9/10所属服务、端口、metadata及私有令牌/诊断目录均已清理；旧自动化保持PAUSED。所有改动未提交推送，原型181/历史失败保持。

主要证据：`docs/evidence/builder-post-round2-20261109/v24-integration/fixed-candidate1/candidate-reproduction.json`、`v24-integration/nl04/original-terminal-safe.json`、`v23-integration/nl04/v24-hypothetical-fullpath-token-budget.json`、`qwen-native-tool-protocol-a/harness32-actualCPP-diagnostic/isolated-source-freeze.json`、`fixture10-v24-a-owned/cleanup-final-safe.json`；独审在`docs/evidence/builder-next-mainline-20261109/c-nl04-original-failure-audit.json`。
