# C：生成RAG有界质量链

本批主线没有偏离：上一批真实检索/神经重排/来源/回归/发布已验，当前生成能力是缺口。本角色仅改rag/quality.py、quality/regression.py与专属test_r2_rag_generation_quality.py；共享API/SDK/UI归父agent。

v4 scope为local-pretrained-generative-rag-cited-numeric-facts-v4。expected从当前授权不可变来源重算真实检索和生成，传入实际Agent人设。validate_run核对完整v4 payload、先来源后答案序列以及本地确定性生成的完整输出；模型、prompt、人设或来源漂移不能靠复制文本绕过。匹配结果必须含有限数字单位锚点，且锚点属于实际引用片段，不仅是其他未引用检索候选。

回归源绑定保留模型manifest、prompt摘要、参数与检索阶段；只排除输出答案摘要、输出token量和引用编号后比较稳定来源。原Run输出仍必须经真实模型重验。v4评分比较归一后的中文/阿拉伯整数+年月天/工作日/小时/分钟/元/%等有限单位及引用集合，不要求全文相等；至少一个数字事实，缺事实不通过。旧v1-v3原精确答案规则及policy hash不改。

这是可审计的字面数字事实/引用回归，不是通用语义正确性、faithfulness、否定/关系理解或生产准确率。即使“并非30个月”与“保修30个月”拥有相同锚点，本评测也无法区分，测试明确保留该局限。模型是否准确必须另做人工/更全面语义评测，不能将发布达标解释为事实正确保证。

第一阶段验证：Ruff通过；纯规则2通过/1已知warning；git diff --check通过。1个实际全链测试已编写，包含真实上传/神经索引/Run/固化冻结/实际子Run/报告/服务发布检查、generation模型/prompt/引用篡改、阶段篡改、模型缺失、索引损坏与撤权；等待父agent模型下载后集中真实执行，当前不冒称通过。测试业务通过HTTP实际runner，Agent版本仅作为后端测试夹具创建，产品全链另由F真实UI证明。

父集成补充：父实际生成质量/计量17通过，无实际模型skip；生成后增加fresh session当前JWT/ACL、index与模型复验，并通过独立撤权竞态测试。数字事实边界保持。
