# F：本地生成式RAG真实UI验收入口

主线未偏离：上批真实神经检索重排与来源摘录已有闭环，本批验证同一文档和新Agent的真实生成引用、评测与发布，补上生成能力缺口。F只编写启动器和UI测试，不修改产品实现或代办业务。

交付：`scripts/start_r2_rag_generative_fixture.mjs`、`apps/console-web/tests/browser/r2-rag-generative-mainline-ui.test.mjs`。二者node --check通过。实际完整运行由父agent集中执行，本报告不提前计通过。

启动器要求真实迁移、formal质量门槛及显式`--r2-rag-generative`/neural/RAG profiles，读回metadata.generative_rag=true；safe-env显式传绝对Embedding模型根与生成模型根。仅127.0.0.1临时服务，owner PID、令牌私有元数据与自有服务生命周期沿用既有隔离协议。模型准备/下载由A完成，启动器不下载或安装，不预建本批文档、Agent、索引或报告。

UI测试真实选择合成TXT文件上传并解析双chunk，读取真实Embedding/CrossEncoder目录并显式建神经索引；选择知识回答方式“本地生成”，显式核验生成模型和摘要，实际检索重排后检查生成答案含30个月（或三十个月）与[1]引用、真实输入输出token、生成元数据及阶段。交接提示携带生成摘要，Builder以当前用户重新核验，显式固定挂载并保存新Agent及人设。安全0%候选执行正式Run，检查实际生成模型锁与模型回答DOM事件、三检索/融合/神经重排阶段、固定来源，再通过产品页面固化、冻结、真实子Run回归、v4有界数字事实/引用scope报告与持久100%发布。

分支验证：同Agent无命中完成，零生成token与未调用生成模型明确可见；文档停用后旧Run来源拒读、旧质量报告重新核验不通过且放量按钮锁定。该UI只验证代表性数值事实与引用，单候选不证明改变排序，不将其称为通用faithfulness、语义准确率或生产质量。

业务操作仅产品DOM和真实HTTP触发，无page.request、route替身、响应正文读取、API/DB代办业务。仅隔离身份文件供登录，wire只记录method/path/status。新证据目录`docs/evidence/r2-rag-generative-20261106`，截图统一generative-前缀，支持R2_RAG_GENERATIVE_EVIDENCE显式覆盖，不写历史证据。未自行启动长驻服务、未开子agent、未提交推送。

父集成补充：父首次完整真实UI1/1已通过（mainline-ui-answer.log）；正式Run通过完整当前授权读回直接展示本次生成式回答，随后固化/冻结/真实回归/报告/持久100%发布和无命中/撤权。新加UI事件跟随检查曾失败，诊断保留；实际后端stream另1/1验证，不冒称UI跟随通过。最终组合和固定候选见统一报告。
