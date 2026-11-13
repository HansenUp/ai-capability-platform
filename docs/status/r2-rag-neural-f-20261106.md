# F：本地预训练模型真实UI验收入口

已交付隔离启动器 `scripts/start_r2_rag_neural_fixture.mjs` 和真实业务UI测试 `apps/console-web/tests/browser/r2-rag-neural-mainline-ui.test.mjs`，两者 `node --check` 通过。实际浏览器运行由父agent统一执行，本报告不提前计通过。

启动器显式使用 `--r2-rag-neural`，要求ready元数据 `pretrained_rag:true`；safe-env保留绝对 `RUNTIME_RAG_MODEL_ROOT`（默认本仓 `.local/rag-models`），不下载、不隐式安装模型。只暴露127.0.0.1临时端口，记录owner PID并清理自有服务/缓存。环境夹具不预建本批文档、神经索引、Agent或质量报告。

测试通过文件选择上传一份包含保修和天气两个真实切分片段的合成TXT，显式读取本地模型availability/manifest并构建预训练索引；分别vector、hybrid、hybrid+neural-rerank创建Agent、当前human重新核验并绑定模型/索引，0%候选正式Run，读取实际模型manifest、实际阶段及来源，显式固化v3模型/参数/阶段摘要，冻结并执行真实子Run回归，核验v3质量scope和发布引用后持久100%放量。向量分支使用中文语义问题“这台机器坏了可以免费维修多久？”，不依赖上一批手工概念词表。

实际阶段仅核对有启用才有候选；神经logits按有符号原始分数展示，不当概率。UI源文档包含不相关天气片段；算法与模型相关性对比的独立数值证据由A/B实际模型专项提供，UI不假称证明通用召回率或每次必然改序。回答仍为来源摘录，无生成式LLM。

末尾验证无命中、文档停用后旧Run内容拒读，以及三份已发布质量报告阻止再次放量。所有业务操作仅可访问产品DOM与真实HTTP请求，不使用 `page.request`、route替身、隐藏响应读取、API/DB代办业务。token只从隔离fixture身份文件用于页面登录；wire证据只记method/path/status，不记凭据。

本批默认证据目录独立 `docs/evidence/r2-rag-neural-20261106`，支持 `R2_RAG_NEURAL_EVIDENCE`；组合重跑旧test时父agent须同时设置各旧evidence override到本批，历史目录只读。未自行启动长期服务、未创建子agent、未提交推送。
