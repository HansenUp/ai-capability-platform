# B：显式本地生成RAG执行契约（2026-11-06）

已交付 `services/runtime/src/runtime/rag/generation.py`、`retrieval.py`、`execution.py` 与 `tests/test_r2_rag_generation.py`。本批实际模型下载仍在进行；B交付不冒称真实生成或完整UI已验，父agent集中实际strict复验。

配置：既有 `synthetic_rag` 下显式 `generation:{model_digest}`，只允许既有预训练 `search.neural`、hybrid与神经rerank同时开启。缺省generation不改变v1-v3行为，显式null、未知字段、坏摘要、非神经检索均拒绝。

`generation.complete(result,query,system_prompt="")` 在已经授权的检索结果上执行生成；query摘要须一致。父runner在既有budget/hooks后调用，实际Agent人设传入固定提示。A生成适配器负责ChatML封装、真实token上限、固定本地CLI与取消kill/reap；B通过 `await generate_async` 调用，无后台to_thread子进程。

v4 schema为 `local-generative-rag-v4`，algorithm为 `pretrained-hybrid-neural-rerank-local-generation-v1`，保留原pipeline/stages/index以及模型摘要，另加generation模型manifest、prompt版本及摘要、status、真实input/output tokens、finish_reason、答案摘要、引用编号与政策。生成回答至少包含一个合法 `[1]` 式检索来源引用；越界/空/超长/不完整输出拒绝，无摘录fallback。无命中不调用生成，保留明确NO_MATCH但仍重验配置模型。引用编号合法仅为有界结构检查，不能证明语义忠实。

`execution.validate`复验生成模型，`turn`按真实生成usage记录模型和token。旧模型自由RAG adapter仍是受限离线编排入口，不将其名称当成没有实际本地生成；本批新模型由固定digest独立锁定。

验证：

- 本批非模型契约12通过，actual1待父在下载后strict执行（此次用-k not actual明确排除，不计通过）。
- 旧retrieval/hybrid/vectors兼容50通过，1已知Starlette弃用警告。
- 三生产模块mypy通过；Ruff通过。
- 专属actual测试要求实际模型生成中文来源回答、非原NO_MATCH、tokens>0、引用与摘要模型一致并可重放；`RUNTIME_RAG_REQUIRE_MODELS=1`下缺模型失败，不能skip。

质量C独占quality.py/regression.py，已收到complete与人设接口；父独占runner/API/SDK/共享接线。尚需集中实际模型、端到端权限/异常/发布与固定候选验收。

父集成补充：父集中真实生成/质量/计量17通过。最终prompt为通用7天示例+自然编号资料（仅trim片段边缘空白）+实际Agent人设，原始citation文本/hash不变；拒绝仅引用无正文。首次真实模型及空白失败保留，未降级或手补答案。
