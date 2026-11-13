# A：本地生成模型与离线适配（2026-11-06）

本批承接此前已验的Embedding/神经重排闭环，补生成式回答这一明确主线缺口；不扩R3、不接外部付费模型或生产。A仅拥有新生成模型适配、模型锁、显式准备脚本与专属测试，B拥有引用编排，父agent负责共享入口和统一验收。

## 固定模型与运行边界

采用官方[Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF)，固定revision `9217f5db79a29953eb74d5343926648285ec7e67`，Apache-2.0；Q4_K_M权重491,400,032字节，官方LFS SHA256 `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`。官方[llama.cpp b10566](https://github.com/ggml-org/llama.cpp/releases/tag/b10566) ARM64预编译运行时，CPU1线程/ngl0/device none且关闭KV/op offload，temperature0/seed42，完整ChatML context2048，最多256输出token。完整39文件547,177,150字节，逐文件摘要与固定URL/参数见 `docs/models/rag-generative-model.json`，manifest `d0f64600d6a33821a6382aef4dde642c1dc99492331749f17694601fccaeac00`。运行时归档SHA由官方HTTPS下载后本地计算，不冒称独立发布者签名校验。

公开下载使用系统curl并保留TLS验证；固定revision API提供权重LFS摘要。因网络带宽，先串行下载前缀，再显式HTTP Range分8段下载剩余部分并整文件SHA验证；原串行进程已识别后终止。未调用已有Ollama服务或修改其本地模型。公开权重只保留`.local/rag-models/generator`，不入源码归档。无需增加Python推理依赖。

## 接口与错误出口

`public_manifest()`提供固定公开锁；`verify_model(expected_digest)`检查平台、manifest和每个文件SHA，拒绝额外engine文件和symlink。`model_catalog()`提供available状态，无本地绝对路径。`render_prompt()`公开真实完整ChatML供父agent计量；`generate()`/`generate_async()`返回原模型答案、实际token用量与finish_reason。

推理使用独立llama-completion子进程，无HTTP服务、stdin输入、继承token/proxy/DYLD/LLAMA_ARG配置、下载、remote code或摘录fallback。冷调用复制并逐项校验private临时快照，避免执行读取校验后变化的权重/运行时；结束删除快照。先用同GGUF llama-tokenize完整计数，输入加256预留达到2048即拒绝，不截断资料/人设/问题。单CPU槽位等待、预计数和推理共享60秒截止；取消事件0.1秒轮询，kill并回收子进程后返回取消。缓存按root/manifest/prompt绑定真实生成结果，每次访问前仍全文件验真；不声称每次回归物理再次推理。

CLI返回失败、空答案、缺token证据、上下文溢出均受控失败。达到输出上限标length交B拒绝；引用必须由模型实际生成，A不会补编号、改写模型答案或把CLI成功当正确性。B另检查引用号确属检索结果；该检查不证明语义忠实。0.5B小模型只用于合成本地链路测试，不代表一般中文知识问答质量。

## 定向验证

固定权重整文件SHA与全部39个本地文件核验通过，offline prepare PASS。strict `RUNTIME_RAG_REQUIRE_GENERATIVE=1` 专项13/13、0skip通过，含真实CPU生成、同GGUF预计数拒绝溢出、warmcache后缺权重拒绝、真实子进程取消/回收及async取消等待清理；Ruff与mypy单模块通过。实际模型smoke调用当前通用`prompt_for`及Agent人设，答案“这台机器的保修期是30个月。[1]”，137输入/15输出token、约3.08秒；模型原始stdout/stderr与tokenizer证据见model-actual-smoke.json。该测试先clearcache，实际执行tokenizer与completion，非合成答案或引用补写。

首次实际CLI发现ngl0仍会尝试Metal KV/op，受限环境初始化失败；修复为device none并关闭两种offload，失败raw保留model-cli-metal-failure.json。首个复杂JSON资料提示真实答出30个月但漏引用，simple指令也可能漏引用或只答[1]，初次1失败/12通过保留models-a-actual-initial.log。采用通用异事实few-shot（7天发货示例，实际问题30个月保修）及线性资料后模型实际生成完整答案和引用；不是向模型灌入本题答案模板。父agent额外拒绝仅引用无正文输出；引用格式成功不等于通用忠实性。对比失败/成功均保留model-prompt-comparison*.json、model-citation-missing-initial.json。

权重与engine共547,177,150字节保留；原串行和分段下载均结束，分段/tmp副本、重复解压runtime目录和下载辅助残留清理。无模型服务启动、无用户Ollama变更、无提交推送。A定向通过不替代父agent完整UI、质量回归与发布集中验收。
