# B：逐事实引用支撑与语义评测器

主线没有偏离。上一批只能比较数字单位与引用集合，可能放过否定、错误实体/关系、错引和答非所问；本批B新增rag/faithfulness.py、专项测试和独立20项合成挑战集，接入点与回归/报告/发布由C和父agent负责。

显式政策cited-claims-nli-v1固定真实本地中文NLI模型摘要和原有真实Embedding摘要；policy_digest包含模型完整公开锁、阈值、分句/守卫/问句目标及预算，不由客户端提交分数。NLI支持阈值entailment≥0.8且contradiction≤0.1、明显矛盾阈值0.5；Embedding cosine≥0.35仅作相关信号，不作为事实证明。阈值在模型实测前选定，未为场景调低。

答案按句及有限逗号/分号/且/并且等合取拆为有限子claim，句级编号引用分配各子claim。每个子claim的每一个引用都必须由该引用片段中的某个句/有限子句实际NLI支撑，不能从未引用的其他片段取证，也不能靠正确前半句掩盖新增断言。数字/单位、有限合成命名实体和极性字面守卫即便NLI很高也不能被覆盖。源片段用原始UTF8 SHA校验，文本摘要同样raw SHA，不与policy对象的JSON摘要混用；不会修改来源文本。

语义相关性另计算实际Embedding query/answer cosine，并识别有限单主题duration、cost、feature问句目标；“保修多久”答“免费维修”即使同源且把自身当reference也不能通过。不支持的问句、多意图/并列问句、预算超限、空或错误引用、模型不可用或NLI不确定均unknown/failed，不能通过发布。Embedding锁明确128token截断，它只是相关信号；完整事实支撑由不截断NLI pair及全部有限子claim控制。

相对冻结reference的语义完整性采用双向原子claim覆盖：每个actual子claim需某个reference子claim蕴含，每个reference子claim也须actual子claim支撑。避免全句合取首半真掩盖遗漏。reference不进生成提示；只与相同生成答案自比较本身不能证明全部问题需求已满足，故单独question target闸门不可省略。

接口：同步policy(model_digest, policy_version)和evaluate(answer, citations, query, expected_answer=None, *, model_digest, policy_version)。C负责to_thread和返回后的fresh ACL/model/index复验。输出local-rag-faithfulness-evaluation-v1，包含model/policy/answer/query/reference hash、逐claim hash/引用编号/源句与片段hash、NLI分项、理由、语义相关性与双向reference覆盖；不复制答案、claim原文或业务源正文。A的infer_many一次收集批量pair，实际逐pair固定shape推理并前后hash，最多48pairs，避免每pair重复读400MB且不因同批伙伴改变分数。

## 验证和边界

13项初始规则/契约unit通过；保修期间费用问句target识别及多意图unknown补强后15项unit通过，Ruff/mypy通过。独立20项真实模型挑战包含4支持（含改写与无数字事实）及16否定/实体/关系/数字/单位/错引/多引/无引用/同源答非所问/合取污染/遗漏/注入/未知问句反例。

首次实际挑战3支持通过、1合法费用答案unknown、16负例无误放。原因是“保修期间可以免费维修吗”被过宽的“保修期”规则误识时长问句；修正明确时长问法，增加同源错误费用答案+自身reference仍拒绝测试。NLI/Embedding阈值没有降低，初次b-benchmark-initial.json留存。第二轮4支持通过、16负例拒绝，15pytest通过；最终增加多意图边界后的完整模型验证见b-actual-final.log和b-benchmark.json。

挑战集是小型人工合成集合，不是随机样本、概率校准、生产准确率或通用faithfulness保证；真实模型也可能错判，分数不是命题真实概率。NLI不确定会拒绝部分合法同义改写（A实测“质保服务”一例entailment约0.48），不为通过降低门槛。有限分解不是一般原子事实抽取；不支持联合多跳、单位换算、开放式/多意图问答或任意实体关系推理。合成命名实体字面守卫有界，其他语义依赖固定NLI模型。最终正式UI、质量/发布、安全和固定候选由父agent集中验收，本角色不以unit或挑战集替代完整主线。

最终B验证：16/16 pytest通过、0skip、1已知Starlette warning（28.32秒）；20项实际挑战4支持/16负例全部符合预期，无误放或abstention。最终模型摘要3339822b2b876aaff3e840da4a93bbf13eff770293d1616a7dd8f85de8a49e58、policy_digest 62774e77986ed41913daf27705999ff8d1414cd6ca10224308f3d83287d5b67f。b-actual-final.log/b-benchmark.json/b-unit-final.log/b-ruff.log/b-mypy.log可复查。文件所有权现交还父agent，后续统一固定候选结果为准。

父集成补充：父按H独立原样反例新增显式中文noun-prefix主体和query主体绑定、同主体同关系量/极性冲突unknown、无连词多target unknown与歧义主体unknown；模型/阈值未变。B原20挑战复跑仍4支持/16拒绝，H原7和额外省略主体均按预期拒绝/支持，初始3误放留存。
