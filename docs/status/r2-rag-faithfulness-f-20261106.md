# F：事实忠实度与语义质量真实UI验收入口

主线未偏离：上批已经完成本地真实生成与引用到发布，本批验证显式固定语义评测模型和政策后，事实支持、引用支撑和语义回归真正进入同一Agent产品闭环。F只交付隔离启动器与UI测试，不代办业务或修改产品实现。

交付scripts/start_r2_rag_faithfulness_fixture.mjs与apps/console-web/tests/browser/r2-rag-faithfulness-mainline-ui.test.mjs；二者node --check通过，实际完整浏览器执行由父agent集中完成，当前不冒称通过。

启动器使用真实迁移和formal profile，要求显式--r2-rag-faithfulness及生成/神经RAG依赖，核验metadata.faithfulness_rag=true。safe-env显式传Embedding/生成/语义三个本地模型根，语义默认.local/rag-models/semantic；不下载、不安装、不预建本批文档、Agent、索引、数据集或报告。仅127.0.0.1临时服务，owner PID及自有生命周期沿旧协议。

正向真实UI：新合成保修TXT双chunk上传解析、显式NN索引→知识页本地生成与事实评测策略选择、读取真实NLI目录/固定policy→知识生成答案与编号来源→带摘要和policy hint跳Builder，以当前human重新核验并显式应用、保存新Agent与人设→安全0%正式候选→实际生成Run回答及尚未评分的固定评测配置→来源预览实际评测分项与逐claim支持→显式固化/冻结→真实子Run回归→v5scope/逐事实支持、四分项、NLI政策绑定报告→权威重验后持久100%放量。

负向真实UI：同Agent发起“请介绍设备保修政策。”，该单独query没有当前有限政策可识别的duration/cost/feature目标；实际生成后可保留失败/未知评测样本，但固化/冻结/实际回归后的报告必须不具发布资格，不能显示返回发布交接，手动定位同版本报告引用也必须被权威闸门阻断。该分支证明保守弃权出口，不伪造答案或把有限问句规则泛化为通用语义质量。另保留无命中0生成token、撤权旧Run拒读与旧报告阻断。

所有业务仅产品DOM动作，未使用page.request、route替身、隐藏response正文或API/DB代办。登录凭据只取隔离身份文件，wire仅method/path/status。可见details中的JSON用于核对公开模型/政策和用户当前已授权的来源摘要，不从隐藏响应提取业务标识。证据独立docs/evidence/r2-rag-faithfulness-20261106，截图faithfulness-前缀；历史批目录不写。locator90秒、单链600秒适应真实本地模型和当前权限重验。

F未启动服务、未创建子agent、未提交推送。文件所有权交回父agent，最终实际结果与固定候选以统一验收报告为准。

父集成补充：父补Console新policy/scope消费后已实际取得正向新Agent100%发布；初始Console whitelist阻断保留。阴性query改为实际验证的通用引用要求“设备的保修政策是什么？请用一句话并引用资料编号回答。”，不补事实/引用或替换输出。最终组合由父统一验收。
