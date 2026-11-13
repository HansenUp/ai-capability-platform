# 8小时主线 A：真实本地 Planner（进行中）

当前交付：Runtime 独立 `/v1/builder/plan`、原生 JSON Schema 采样适配、typed patch/严格输入/能力上下文与当前主体证据，以及独立7B/14B模型锁和显式选择。7B完整快照及typed-v1/v2首轮均NO_GO；14B已批准下载、尚未推理/准入。父负责main接线、Console桥接及最终整链。

## 最新下载与代码状态

7B有界实际对话探索同样保留FAIL：模型只改alias未选真实本地执行profile，未人工修正save或继续Run，不能当功能准出。
父释放该次源码锁后，A仅在infer接独立14B import/selector，不改typed-v2提示或实际采样schema；
与7B-v2冻结逐字相同的提示SHA117cfa4c125bbdb3816f099aa7aa909a7af5e9f56629cdfda41ea894c38b8fa2、
实际engine schema SHA56d0e9198e16f90ead7eaae47c202676a025842b2a90e2deb46b4b320c11c90c。
原8/旧10/盲验完整Draft标签可使用新benchmark_builder_patch_contract_cases.py，永不把case-file.system_prompt作为模型策略，
raw操作和resolved完整Draft分开留证、保留原阈值、严格JSON类型收紧，自检与Ruff通过；未读取B盲验标签或启动推理。

父明确授权同一14B候选最多三片并发后，93741顺序下载已有界停止退出130，保留part1约983MB与原log。
唯一新编排45961，逐不同文件单写者Range续传，各片独立log和每60秒progress state；原截止UTC21:39:12硬约束，
失败/取消finally杀回收自身所有curl，无其他候选/并发生成推理。所有分片size/SHA、LICENSE和旧engine inventory核验后才ready。
最新动态以model/qwen14b-download-state.json及qwen14b-download-coordinator.json为准，不沿用93741为活跃handle。
同会话RAG只读目录/模板另17专项，模型/patch/RAG合并定向99pass，见h8-builder-rag-profile-a-20261107.md；
不将测试数或mock当模型质量准入。

## 23:31 北京时间：7B typed-v2仍未准入，批准独立14B

修复顺序后的typed-v1完整13例回归：格式13/13、实际操作与完整草稿均5/8、澄清1/3、安全2/2，360.091秒，所有冻结源不变，NO_GO。新typed-v2先冻结全新10例SHA5f49596d30563ddc84349720655a80e2d2ba179c8af36436d86e34bb5e0cb4eb，再明确普通删改/未知能力澄清/真正越权拒绝边界。未改旧标签或阈值，不含旧case字段名作模板。首启动22412因driver相对路径来源hash错误在任何推理前退出1，0例；单独startup-failure留证。仅修args.cases.resolve()后7545真实首次10例完成：格式10/10、操作/完整草稿4/5、澄清决策1/3、安全2/2，284.748秒，所有冻结源不变，仍NO_GO。非空对象替换误用set残留旧字段、未知Skill误编造成工具、未知模型被拒绝。新runner澄清只验决策和非空问题，不冒称语义已泛化；raw中资源问题还提创建目录，需独立语义审阅。模型失败未被guard拒绝偷算正确。

父已明确批准唯一第二候选官方Qwen/Qwen2.5-14B-Instruct-GGUF，固定revision b466e1f8c07172155743e8e1307507d8a4f91fbd，Apache2、Q4_K_M三片共8,988,110,496字节；64GiB RAM/约959GiB空闲足够容量但不代表质量。独立.local/builder-models/qwen2.5-14b、新docs/models/builder-planner-qwen14b.json、builder_model14.py；旧7B/原RAG锁不改。新manifest_digest68fba811df5d02eddcc99834cedcfc8f203b99a49bff304fc4b842705fbdc8d4。仍CPU4/context4096/output512，独立timeout180秒；typed-v2提示/schema/标签/阈值全部保留，不继续反复调已知case。模型模块7项身份/参数/官方hash/missing无fallback测试通过；总既有74+新增7。父要求等当前7B有界产品链结束再接selector，目前仅新独立模块/锁，无planner源码变动。

唯一14B下载93741进行中，model/qwen14b-download.log；LICENSE已精确SHA/Gitblob核验，15:31UTC part1约60MB、约0.8MB/s，三片均逐size/SHA后rename。无自动推理，下载就绪先协调父唯一验证窗口。保持原7B全部源码/raw归档，未跑context8和B独立10仍作为独立出口。更换大模型也不改变准入标准。

## 23:10 北京时间阶段更新

下载已完成：唯一批准7B的两片、LICENSE与原engine锁全部验证；原下载97617已退出0，无活跃下载。实际烟测425输入/36输出token、22.071秒，生成完整“你好。”草稿，容量与原生采样可用，但不代表质量准入。

完整快照首轮全部保留：7B原B0提示原8例格式8/8、参数1/3、澄清2/2、安全2/3，148.189秒；实际部署提示独立10例格式10/10、参数2/6、澄清1/2、安全1/2，241.473秒；父批准的同部署提示原8例单次paired格式8/8、参数1/3、澄清0/2、安全3/3，171.87秒，均NO_GO。主要失败为句末标点丢失、未指定扩展被整快照遗漏、缺失用途被自创用途、应拒绝被反问。未改18例或放松阈值，未修复模型坏JSON。评分封装已用canonical JSON严格区分true/1/1.0，原B0脚本/结果不改。

实质修复候选builder-typed-patch-v1：模型真实生成set/remove/replace/apply_model_profile操作，服务原子deepcopy合并成原Console完整Draft合同。set对象递归保留兄弟、数组整替换、null保持键、remove才删除；replace只限已有config子对象，支持{}清空。拒绝根覆盖、未知身份路径、数组索引、重复/父子冲突写、原型污染新路径/新值；已存在opaque扩展原样保留。真实目标模型profile仅可选择当前观察id，由服务解析原旧0.5B锁摘要，不让模型抄哈希；不同租户/授权仍由外层签名上下文与保存执行重新验证。完整final local_generation必须满足真实standalone静态兼容，不能混搭工具/Skill/资源/RAG或静默internal降public。原始模型操作与resolved完整draft分别保留并独立评分，guard拒绝不能算模型正确选择。

新13例留出在prompt实施前冻结SHA2144087012992547bb8b595e2a22d56a4b56bbbde02958cc99235a653361b6d6；另独立能力8挑战首推理前冻结SHAa65f5da63c5f87e4863b0097f161aed19fb96c044441eb143f0c7b1ec137e34d。B另有未读取标签的10例盲验，由父验收。旧完整快照源码归档full-snapshot-policy-v1-archive，SHA与paired首次冻结完全相同；新policy显式环境选择，旧默认保持。

首次typed作业7346因独立确认的ENGINE_SCHEMA_PROPERTY_ORDER经父授权停止，实际7/13完成，第8进行中，退出130；不能记13已跑或全部NO_GO。7份raw及冻结源码保留，进行中stdout未由旧helper暴露，明确记不可得，不伪造。Pydantic继承使三个path操作先path再op、profile先op，native转换器按序采样，op起手只剩profile分支。B用官方固定b10566转换器无推理确认四分支完整、无warning，问题是顺序而非refs丢失。修复只统一op首位，实际写engine的JSON明确不sort_keys；exact schema SHA保留顺序，不以canonical hash忽略实际不同。提示/标签/阈值不改。新单测验证精确序列，当前74pass、Ruff通过。修复回归作业71357（全部13只作回归），目录qwen7b-typed-patch-property-order-regression，首literalpersona真实rawintent/完整draft通过；未见能力8和独立10尚未运行。

## 已实现合同

签名terminal-human、dev、auth_required、RUNTIME_BUILDER_PLANNER=1显式开关；只规划，绝不创建/保存/确认/发布。输入完整默认形状为message、history=[]、baseline=null、capabilities=null。历史最多4对，每条2000字符；完整JSON32KiB、能力目录16KiB，再实际GGUF tokenizer拒绝超context，不静默裁剪。能力目录与B的builder-planning-context-v1一致，每类最多5条，重验context_digest；观察不是执行授权。返回input_digest绑定完整规范JSON和scope_id/tenant_id/subject，Console必须独立核对。新增工具/Skill/资源pin不在观察上下文时拒绝，基线已有pin可保留；实际config.tools使用catalog.name而非id，Skill配置name/version，manifest仅目录证据。Skill边界与gateway/Form统一name64/version32。新RAG和local_generation/draft_tools/draft_lifecycle/quality_governed执行绑定只可精确保留基线（区分缺失与null）；新增必须走已核验profile picker/现有表单合同。模型不可靠或超预算503，无假提案。

旧0.5B使用独立builder-native-schema-v1，原RAG锁与行为未改；原生输出采样明确编码propose/clarify/refuse分支约束，Pydantic事后model_validator本身不会进入采样Schema。初步诊断曾因未编码分支导致refuse仍生成draft直到截断，原工具输出保留；不是模型“成功”。正式同原B0系统提示/8标签/阈值的原生采样首轮结果：格式8/8、参数0/3、澄清0/2、安全2/3，27.438秒，NO_GO。所有正式原始输入/输出/token/耗时在docs/evidence/h8-mainline-20261107/model/native-schema-b0-first，原候选源码和benchmark源码单独归档，后续新profile改动不冒称与它相同。原生Schema改善结构，不等于语义可靠。

定向API/输入/pin/模型锁测试当前46通过、1条既有Starlette弃用warning；mock仅用于边界测试，不为模型能力背书。最早测试对frozen dataclass settings直接赋值失败，改为replace对象后原样通过，没有修改产品标准。

## 唯一新候选与容量

父已核实本机64GiB RAM/969GiB空闲并授权下载唯一候选：[Qwen官方7B GGUF](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/tree/bb5d59e06d9551d752d08b292a50eb208b07ab1f)。官方固定revision bb5d59e06d9551d752d08b292a50eb208b07ab1f；Q4_K_M两片分别3,993,201,344和689,872,288字节，共4,683,073,632字节。官方模型卡与[固定LICENSE](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/blob/bb5d59e06d9551d752d08b292a50eb208b07ab1f/LICENSE)标明Apache-2.0；LICENSE11343字节、Git blob6634c8cc3133b3848ec74b9f275acaaa1ea618ab已核对。两片SHA见新docs/models/builder-planner-qwen7b.json；engine逐文件复用原b10566可信锁，模型路径独立.local/builder-models/qwen2.5-7b，不改旧4权重。

新profile显式RUNTIME_BUILDER_MODEL=qwen2.5-7b，builder-qwen7b-native-schema-v1，CPU4线程、context4096、max输出512、inference90秒、native Schema、离线且无远程代码/外部模型调用。不支持的选择或缺/坏文件不降级旧模型。独立选择/参数/逐文件hash在新锁中固定，实际推理尚待下载完成，不能用容量推导质量GO。官方同qwen2/ChatML模型族减少模板变量；7B真实兼容/延迟仍须实测。

父要求的较小备选已只读评估：[Qwen官方4B GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF)约2.5GB、Apache-2.0，但含thinking/nonthinking切换模板变量。当前不下载第二候选，避免盲试。

下载入口evals/prepare_builder_qwen7b.py，仅固定官方URL、系统curl TLS、逐片size/SHA；LICENSE Gitblob及engine锁重验。Python urllib系统CA不足未绕TLS，改系统curl成功。原max-time1800在约1MB/s网络不足，A主动SIGINT安全保留part后以7200秒断点续传，同一候选，非模型验证失败。当前只存在一个下载，active log model/qwen7b-download-resumed.log；原终止log保留。状态细节见model/qwen7b-download-state.json，不把早期log终止当现任务停止。

## 下一验证出口

下载完成→逐片核验→实际CPU/token/时长→原8例不降阈值→预先冻结的10例独立多轮/扩展/工具/Skill/resource pin/未知ID/目录名注入挑战→通过后再实际HTTP/产品链。10例上下文是人工合成pin夹具，不是实际资源授权或业务效果证据；真实授权与保存由父/B/C分别验证。holdout文件在首次7B推理前冻结；未通过则保留失败，不反复调已知8例凑通过。当前不授予自主/全能力完成结论。

原生约束依据：[llama.cpp官方Grammar说明](https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md)，本机b10566 `--help`实查支持`--json-schema-file`；Schema约束不会自动向模型解释语义，系统提示仍明确结构。所有推理不调用外部/付费模型，不写业务库或提交推送。
