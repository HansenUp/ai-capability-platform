# 本地生成式RAG主线统一验收（2026-11-06）

结论：未偏离R0–R2主线。本批补齐上一批“真实Embedding/神经重排已通，但回答仍摘录”的缺口，实际本地生成、编号引用、正式Run答案、评测回归和质量发布完整闭环通过。八角色三槽执行及统一验收完成，R2整体仍未完成。

## 主线结果

新合成TXT经产品上传、解析切分、显式建预训练索引，固定混合检索/神经重排和生成模型摘要；知识页实际生成答案，经提示交接至Builder，由当前human重新核验并显式绑定、保存新Agent和人设。安全0%正式候选执行实际生成Run，完整授权读回后直接显示生成回答、引用编号、检索stage、模型manifest和真实token；显式固化预览/同意、私有集冻结、真实子Run回归、权威v4质量报告，再发布重验并持久100%放量。无API/DB代办UI业务步骤。

首次完整生成UI1/1后，在全新数据库组合6/6通过：生成式RAG、旧预训练三模式摘录、旧合成三模式、关键词RAG、纯文本双版本发布回滚审计、独立工具审批。无命中为完成且0生成token；撤权后旧Run内容拒读，旧报告不能继续通过放量核验。阶段单候选截图不证明重排改序或通用召回准确率。

最终图及JSON以mainline-ui-final.log、rag-generative-mainline-ui.json和generative-前缀截图为准。H实际查看首次完整UI证据并记录当时IDs；最终组合刷新本批同名图，父agent另实际查看最终正式来源和持久发布图，属于最终Agent generative-ui-1793950170427@1。历史批目录未覆写。

## 实际本地模型

新增官方Apache-2.0 Qwen/Qwen2.5-0.5B-Instruct-GGUF，固定revision 9217f5db79a29953eb74d5343926648285ec7e67，q4_k_m权重491,400,032bytes；llama.cpp b10566官方Darwin ARM64引擎及动态库一并锁定，生成工件39文件共547,177,150bytes。锁见docs/models/rag-generative-model.json，manifest d0f64600d6a33821a6382aef4dde642c1dc99492331749f17694601fccaeac00。

明确CPU/device none，关闭GPU/KV/op offload；temperature0、seed42、单线程，2048上下文、最多256输出token、60秒有界排队/推理。固定ChatML模板，无模型远端代码或Jinja执行。同GGUF tokenizer在生成前核验完整输入和输出预留，超限拒绝，不截来源。实际CLI统计token，生成前准入/预算/权限，返回前再验权限；质量生成后另用fresh session/JWT/当前ACL/index/model复验。取消可杀死并回收CLI，无模型常驻服务。

工件逐文件size/SHA固定，每次调用含热cache先验完整性，执行使用私有已核验副本；确定性结果可缓存，不声称每次回归都物理重新生成。只有显式prepare --download下载，推理不联网、不安装、不调用付费模型或回退摘录。旧v1-v3缺省行为保持，新generation仅允许本地预训练hybrid+neural rerank。v4绑定实际模型/参数/prompt/答案摘要、usage及引用。

生成模型保留.local/rag-models/generator；原两检索模型保留.local/rag-models/{embedding,reranker}，三模型及引擎总810,382,649bytes，最终逐文件重验一致，不入git或源码归档。模型准备复验：`.venv/bin/python scripts/prepare_rag_generative_model.py`（不带--download为离线核验）。

## 失败修复和质量边界

首次CLI因默认Metal offload在本机失败，显式CPU参数修复；最初长指令/JSON提示曾漏引用或仅输出[1]，均保留真实失败证据，未手工补答案或引用。通用异事实few-shot示例“7天发货”与自然编号来源后，真实模型从目标资料生成30个月[1]，没有把目标事实写进固定提示。

完整UI随后发现512字符片段边缘空白使小模型漏引用，受控409拒绝。padded/trimmed实际对照见prompt-whitespace-comparison.log：仅对模型提示trim片段边缘空白后通过，原来源全文、chunk hash及展示保留，实际提示摘要绑定规范化输入。仅引用无正文、无/越界引用、空/超长/不完整答案明确失败，无摘录fallback；知识页显示受控错误码，不暴露服务器错误正文。

正式Run新增直接显示当前完整授权读回的唯一model.response，状态/身份变化清除，不要求用户先读流才能看到答案。初次UI跟随诊断失败仍保留，不冒称当时通过；冻结源码后另以真实UI跟随同Run、读到model.response和正常流结束、重新读取再走完整质量发布，1/1通过（generated-follow-ui.log）。该专项临时脚本首次插错页面位置的失败也保留；最终执行源码保存在follow-confirmation/ui-follow-source.test.mjs。后端实际生成stream另1/1通过。无命中文案明确未调用生成。

质量scope local-pretrained-generative-rag-cited-numeric-facts-v4。原Run对模型/提示/真实输出及引用完整重验，回归允许改写，比较固定来源/生成契约、归一整数数字单位事实及引用集合；至少一个数字事实，数字须属于实际引用片段。旧摘录仍精确比较。不能识别否定、关系、单位换算或一般语义忠实，引用合法不等于事实正确，发布通过不是通用faithfulness或生产准确率。0.5B量化模型对提示敏感，代表样例成功不外推真实业务质量。

## 最终集中检查

|检查|结果|证据（docs/evidence/r2-rag-generative-20261106）|
|---|---|---|
|全新数据库真实UI|6/6|mainline-ui-final.log|
|稳定源码真实UI跟随及完整后续质量发布|1/1，单列不重复累加主线|generated-follow-ui.log|
|页面权限/异常契约|17文件54/54，与真实UI分开|browser-regression.log|
|Console完整后端|647通过/1已知warning|console-full.log|
|Runtime受影响回归|223通过/1warning，非全Runtime|runtime-affected-final.log|
|API契约/消息|121通过/1warning|api-contract.log|
|前端单元|727/727|web-unit-final.log|
|SDK/候选校验器|90/90|sdk-verifier-initial.log|
|模型/生成质量/安全|实际模型13、生成质量计量17、安全13；均strict无模型skip|models-a-actual-final.log、generation-quality-actual.log、g-security-final.log；最终源码另由固定候选重验|
|静态检查|14生产模块mypy/Ruff通过|mypy-final.log、ruff-final.log|
|固定候选|1351文件、55核心文件，736通过/2环境跳过/6已知warning，229第一方模块来自候选，工作区来源逃逸0|candidate-reproduction.json及.logs|
|迁移/构建|Runtime0022、Console0010_agent_revision及init_db冷启动通过，SDK/双端类型及构建通过，无skip-build|candidate-reproduction.json|
|清理|3套自有夹具9端口关闭，合成令牌/DB/缓存与故障副本清理；模型保留|service-cleanup.json|

最终固定候选相对上批25修改/25新增/0删除，保留19历史桌面诊断排除；源码冻结后0漂移。初次归档脚本普通git输出遗漏非ASCII路径，已在运行候选复现前改为NUL分隔重新固定，最终含原型等1351文件、无删除。源码归档保留/private/tmp/r2-rag-generative-20261106-candidate.tar.gz，外部只读权重通过冻结锁显式复验；候选复现临时目录自动清理。

统一机器汇总acceptance.json，模型model-installation-final.json，分工docs/design/r2-rag-generative-eight-agent-plan-20261106.md及A–H报告。未提交、未推送、未接生产或真实业务。Console39仍16有界/23部分，原型181编号不变；ANN、多格式/多文档、生产连接器、全面生成语义质量等继续保留。
