# 独立对话RAG候选桥接准备

新增Console builder_rag_candidates.py，独立router已由root注册到Console main，Runtime reader也已注册；未接当前v4 build_context/PlanInput/conversation或decoder。GET `/builder/sessions/{sid}/rag-candidate-profiles` 与可复用async build_candidates，对接A `/v1/builder/rag/candidate-profiles`，供未来v5观察上下文另批集成；本步不是新R3、也没有改变当前native输入。

每次要求当前ADMIN、签名terminal human、owned session及目标访问，Runtime读取后再次owned target检查。无caller query/catalog/body或指定doc selector；Runtime按当前human选最多一份已索引TXT、最多keyword/neural_generation两候选。公开metadata与原索引/embedding/reranker pins和完整模板精确匹配；profile_ref严格等于完整profile canonical JSON SHA256，未知字段、原文、路径或模型inventory不静默投影成另一个digest。

完整模板仅public/tools[]/synthetic_rag，神经模式固定hybrid/rerank/neural与generation/evaluation结构，digest形状及文档index/model binding一致。实际模型资产/当前源权限由Runtime原factory权威验证，Console不重复造factory或资产校验器。读取不会应用模板到baseline，不清unknown_ext、不保存/创建Agent、索引、Run或生成问答；神经verify_index可能实际重算embedding，不能称零任何推理。

items整体6KiB、响应16KiB，覆盖两个mode状态且固定unavailable代码；无文档/缺神经依赖不假装可选，源401/403/404/409/503保持拒绝、不返回此前候选或偷偷keyword fallback。Console整体wall30秒包含身份和RPC，单RPC27秒覆盖Runtime整批25秒。超时不承诺后台native线程已物理停止。

30项独立ASGI/API测试通过（1.73秒），Ruff0，1既有Starlette warning；测试复用真实Console数据库/当前角色归属，但Runtime为明确transport替身。isolated FastAPI只挂新router，没有更改生产main。覆盖两模式/稳定ref、已有未知扩展不动、无文档与缺mode、scope/owner、坏ref/已重算hash仍坏pins/私密字段/metadata路径、条数/响应预算、caller selectors、源拒绝、末尾撤权及实际慢滴答wall取消。成功仅一条Runtime GET，无validate/build/search/生成或写RPC。日志builder-rag-candidates-console-first.log。

fresh12 native为另获父grant的唯一批18515，本文不改变其v4 core/locks/driver/cases；进度和终态另记，不把候选桥接测试当模型语义通过。

v5新增纯投影 `planning_observation`，输入必须是本请求由build_candidates获得的server-owned envelope，并重验tenant/user/session/agent/version、完整profile/ref和原文档pins。与A独立RagObservationContext精确对齐：protocol/status/items/complete/selection_is_authorization/context_digest六键，canonical JSON（Unicode保留、sort_keys、compact、禁非有限数）排除context_digest后SHA256。非空为verified_matches，真实无候选为no_verified_matches；源失败继续拒绝，不降成空成功。整体含摘要最多6144bytes，深拷贝profile，不应用模板或删除baseline扩展。测试包含A实际typed模型的纯解析互验；不改旧v4输入、不触发native。
