# F 正式质量链界面交付

日期：2026-11-06。范围：console.debug.05、console.release.01/05的质量链产品入口。本地合成子集，不声明R2或39项全量完成。

## 实现

- Evaluations页新增QualityWorkbench，保留原隔离合成诊断并标明无发布资格。
- 页面内存中显式应用用户令牌；身份代际与AbortController防止旧响应跨身份残留，不保存令牌至本地存储。
- 本人Run ID/last_seq和字段选择→无写入脱敏预览→显式确认固化，展示经服务端策略处理的文本。
- 私有数据集创建、编辑、列表/详情读取、冻结及摘要，冻结后禁止编辑；不以本地假数据替代服务端结果。
- 候选版本/配置指纹和冻结集的显式回归启动、状态核对、可信报告，展示固定分母、未知通过率、阻断原因和quality引用，不自动发布/放量。
- 每个写操作生成并保留request_id；无法确认响应时锁住所有后续写入，只GET原请求回执。恢复404不解除锁，不重发原变更。
- 使用新增恢复接口：captures/by-request/{id}、datasets/requests/{id}?action=...、regressions/by-request/{id}。
- 服务不可用和未知错误保持明确状态；解析器拒绝fixture报告来源、错误引用、伪造完成性、异常计数和通过率。

## 文件归属

Evaluations.vue、components/QualityWorkbench.vue、quality-chain.ts、tests/quality-chain.test.mjs、tests/browser/r2-quality-chain-ui.test.mjs。未改路由、共享客户端、AgentLifecycle或后端。

## 作者定向验证

- `node --test apps/console-web/tests/quality-chain.test.mjs`：6通过。
- `apps/console-web/node_modules/.bin/vue-tsc --noEmit -p apps/console-web/tsconfig.json`：通过。
- 3条浏览器用例已编写，待主agent统一执行，未声明通过：显式整链界面、响应丢失后只读恢复、身份切换丢弃延迟预览。均为HTTP契约页面测试，不替代真实端到端运行验收。

## 保留差异

当前服务端仅支持public、单条纯文本、model-free、无工具/附件/检索/隐藏上下文来源；有限规则不是通用DLP。数据集仅本人私有，不冒充完整共享成员权限。固定文本比较不是语义/红线评估。质量报告最终由发布端再次核验；前端显示不授予发布权限。未做截图或完整181项视觉验收，响应式CSS需集中浏览器390px复核。

## H独立审查P1修复

H发现当前输入与已加载选择可能脱节，F已修复：

- agent或datasetId变化时同步清除已加载数据集、回归状态、报告和执行同意；启动前再次核对已加载dataset ID/Agent与当前输入一致。
- regressionId变化即清旧回归状态和报告；candidateVersion/config digest变化清旧报告、状态及同意。
- accept服务端选择时以受控同步更新避免监听误清新选择，不把用户待加载输入当已加载资源。
- 报告回读必须匹配当前回归ID、Agent、候选版本、config digest、冻结dataset ID/revision/digest；任何不匹配即拒绝显示资格。报告区展示自身Agent/version、dataset/revision、配置/数据集/执行快照摘要及规则版本。
- dataset与regression读取返回ID不符拒绝。

验证：7条Node单测通过、vue-tsc通过。浏览器从3例扩为8例，新增回归ID变化、datasetId变化、Agent变化、候选版本/配置变化、错误报告绑定5例；待主agent集中执行，不冒称已通过。
