# 规划模型准入与自然语言建Agent主线

用户2026-11-09明确授权，复用A/B/C最多3子agent；不另设8小时或重启ai-8-agent。仅R0–R2本地合成，保留原型181、既有未提交修改和所有旧失败；不真实业务/付费/生产/通知/提交推送。

| 执行者 | 独占范围 | 出口 |
|---|---|---|
| A | 新隔离规划协议/模型候选与纯测试 | 对齐实际GGUF原生工具模板，严格单tool-call GBNF/解析，原安全与typed语义保持；父审阅后旧已消费案例一次诊断，仅定位改善，不计准入 |
| B | Console私有新版本proof适配、capture恢复helper/quality/UI | 精确native原文/映射/资源绑定，不伪造旧采样证据；capture派发前durable intent/CAS、丢响应跨标签当前授权恢复，专属有限deadline协调 |
| C | 新正常/必要澄清/真实越权独立判据及完整UI driver | 输入/oracle先冻且A不读新标签，版本后续只修订metadata；一次原START/原提案/原target/新质量/人工10→0，不修改失败模型输出 |
| 父 | Runtime/bridge实际trajectory、DB迁移/API/SDK/共享入口/global、唯一推理lane与最终集成 | 精确真实ToolBroker参数/结果配对；candidate诊断→独立准入→Runtime实际Run→原提案人工确认保存→真实目标→固化/冻结/新回归/同合格报告10→0；软件候选重现、独审、清理 |

P0现V21/V13误拒结论仍NO_GO。优先有据原生协议候选；没有实际改善前不滚盲版本。原生grammar/完整原文解析/映射可追溯，所有真正拒绝/必要澄清、当前源授权、用户确认与质量门槛保留。不关键词路由，不强制正确答案，不修补坏输出，不提高8条质量断言上限或关闭安全分支。

实际源观察不可由摘要捏造call参数。新trajectory必须从同owned RunEvent snapshot按call_id配对tool.requested input与经原hash/owner校验的tool.result；新版本专用，旧≤V13不改形状。

已发现阻断后段capture：原request id只成功回包后记书签，unknown时新标签找不到。Console0017保存无正文/令牌的原确认元数据；Runtime0023保存原6键request_metadata并提供显式opt-in request_binding，不把路径UUID/本地body伪造成独立回执。未知/404不解锁新POST，当前权限和原Run/preview/seq全部重验。capture专属RPC90/整体120/UI130秒，identity/CAS15秒/source读取10秒；不是质量或物理取消保证。

最终出口必须实际新独立NL链通过；模版手动路径、mock、测试数量或取消通过不能代替。旧C01UNKNOWN、C11重复与unknown/0%、NL02/NL03误拒、CANCEL02前置失败全部保留；CANCEL03仅有界原生取消通过。Skill P2及完整R3–R9仍后置。
