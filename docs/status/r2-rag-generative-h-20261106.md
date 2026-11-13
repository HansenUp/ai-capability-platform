# H：本地生成式RAG独立主线复核（2026-11-06）

源级核对结论：本批没有偏离已授权R0–R2主线。上一批真实Embedding/神经重排、摘录来源、评测与发布已有有界闭环，本批仅补显式本地生成、引用、生成证据质量链；没有转向完整R3知识平台或生产部署。八角色三槽和文件唯一作者安排与依赖匹配。本报告为独立只读审查，未修改生产代码或预建业务数据。

## 已核对的实现

- generation配置必须显式固定模型摘要且要求本地预训练hybrid+神经重排，缺省保持旧v1-v3；非法/null和缺资源失败，无摘录fallback。
- 实际生成路径运行固定本地GGUF与llama.cpp CPU程序。清单绑定公开模型revision、逐文件SHA、CPU/贪心/seed/ChatML/2048上下文/256输出/超时政策。推理不下载或调用远端。真实GGUF tokenizer在生成前检查完整提示长度，不静默截断；执行使用逐文件复验的私有快照。
- Agent人设、固定中文约束、编号检索资料和用户问题实际进入生成prompt；v4保存模型清单、prompt版本与摘要、答案摘要、实际token、终止原因及citation_refs。引用只可指向检索结果编号，缺引用、越界、非完整输出明确拒绝。无命中零生成token并仍复验模型。
- runner在准入、预算及hook闸门后调用生成，真实ChatML分区计量另有local-gguf-chatml-input范围。生成前后检查当前权限和模型；知识search和质量expected同样在await生成后重验当前授权，避免旧ORM对象跨推理边界充当授权证明。
- capture/freeze/真实子Run/report/publish复验完整来源与实际锁定生成输出。有界回归允许中文/阿拉伯数字单位表面改写，比较数字事实和引用集合，至少一个锚点；其范围不是通用事实正确性或faithfulness，无法识别否定、关系、单位换算和一般语义错误。产品和C报告均披露局限。
- 知识页与Builder显式核验模型并固定挂载，路由hint仅提示。晚到选择签名绑定回答模式/modelhash；切换身份/模式/问题清旧来源，既有未知索引写结果保留只读核对及本人ACK出口。前端生成清单参数校验已由父补强。
- F真UI测试只使用产品DOM操作和实际业务HTTP触发；无page.request、route替身、隐藏响应读取、数据库业务代办。隔离tokens只用于登录，wire记录方法/路径/状态，不保存凭据。单候选UI不证明神经改序或一般召回准确率。

## 实际证据状态

初次源审时模型仍在下载、真实UI尚未执行，没有据此声称模型或产品全链通过。后续已读实际模型smoke：初次长提示仅输出[1]，13项模型测试中1失败；改为通用自然编号资料和7天发货示例（未硬编码目标30个月答案），真实模型输出“这台机器的保修期是30个月。[1]”，137输入/15输出token，最终13/13通过。完整离线复验lock为d0f64600d6a33821a6382aef4dde642c1dc99492331749f17694601fccaeac00，547177150字节。该样例成功不代表一般中文准确率。

已实际查看generative-pretrained-index.png：新TXT双片段、真实神经索引及Embedding384/128与CrossEncoder512模型参数可见，旧synthetic256索引明确单列。也查看首轮rag-generative-mainline-failure.png并核对wire JSON，知识search返回409，尚无生成结果；此失败不计通过，最终完整UI和固定候选由后续独审补记。当前主线通过结论须以父agent集中验收为准。Console39仍16有界/23部分、181编号和R2整体未完成边界保持。


后续实际查看生成局部：`generative-knowledge-answer.png`显示问题“设备的保修期限是多久？”，模型实际回答“设备的保修期限是30个月。[1]”，Qwen锁d0f646...及119输入/13输出token/stop可见。`generative-rerank-search-stages.png`显示同片段BM25约3.0108、真实余弦约0.69726、RRF约0.03279及神经logit约8.19054；单候选不证明改序。上述图仅证明知识问答局部，正式Run/质量/发布须继续核对。

已读`prompt-whitespace-comparison.log`：原512切分测试资料带大量边缘空白时，模型答30个月但遗漏引用，产品按引用政策受控409；通用prompt序列化改为strip片段边缘空白后，模型实际给出30个月[1]。来源原文、索引hash、检索阈值及质量门槛未改变，prompt摘要绑定规范化实际输入；未手工补答案或引用。该失败仍说明0.5B对提示格式敏感，不可据代表性成功泛化为生产质量。

## 首次真实产品全链独审结果

父agent `mainline-ui-answer.log`最终1/1通过（约60秒），本次H实际查看以下图，并与同批UI JSON/日志交叉核对：

- `generative-rerank-formal-sources.png`：正式Run用户直接看到实际回答“设备的保修期限是30个月。[1]”，实际神经阶段、原片段、双检索模型与Qwen固定清单一致，生成137输入/13输出token、stop、引用[1]可见。
- `generative-rerank-quality-report.png`：Agent `generative-ui-1793949982919`版本1，冻结数据集修订2，来源runtime-quality-v1，评测范围local-pretrained-generative-rag-cited-numeric-facts-v4，固定分母1/验证1/通过1，质量引用quality:f5614853-0cd9-43bc-abf7-66c7c446eb4d；图中清楚披露数字事实规则不检查否定/关系，不冒称通用正确性。
- `generative-rerank-persisted-release.png`：同一新Agent版本1持久published、100%放量，与质量报告绑定对应。
- `generative-no-match.png`：同文档/索引、无检索候选，no_match、0输入/0输出token、无引用且未调用生成，Run明确收口。
- `generative-rerank-revoked-report.png`：停用文档后旧质量引用重新核验blocked，发布/调整灰度按钮禁用。UI JSON另有旧Run拒读断言；截图本身只证明当前图对应局部。

正式Run产品新增“本次生成式回答”，仅当前授权完整读回、completed与唯一model.response时展示；H源级核对身份/路由/clear仍会使其失效。此前测试试图通过跟随流查看回答而超时，诊断日志独立保留；本批正式UI并未声称已通过该跟随操作。另`generated-stream-actual.log`真实后端专项1/1验证model.response与end_turn，流协议与直接可见答案分别计证。没有通过删除失败记录或伪造页面结果取得上述结论。

本次图像可读，引用、模型、质量和放量证据有明确归属，未发现阻断本地代表性主线的模型/权限/操作缺口。无命中图顶部还复用“本次生成式回答”和通用“使用模型生成”文案，与下方明确未调用生成不一致；已反馈父agent按status细化文案，父已修为“本次无命中结果”与“未调用生成模型”，H源级核对修复在RagSources.vue；最终新库组合由父确认。后续父agent新库6场景组合、固定候选、模型最终摘要和服务清理不由本报告提前宣称完成；首次成功UI IDs仅记录H查看时事实，后续同批组合图若刷新以最终UI JSON为准。

H已完成独立源审与上述实际图像核对，文件所有权交回父agent。R2整体仍未完成，Console39/181旧统计不因本批局部成功自动升级。

父集成补充：父已将no_match区域改为“本次无命中结果”，明确未调用生成；正常区仍“本次生成式回答”。最终新库组合及固定候选由父统一记录。
