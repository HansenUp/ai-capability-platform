# H：独立主线与语义能力审查（2026-11-06）

主线核对：未偏离R0–R2。上一批生成、来源和质量发布已通，本批补足旧数字/引用集合无法判断语义支撑的可信质量缺口。H只读审查生产代码，独占本报告和独立挑战证据，不代办产品业务、不改其他作者文件、不创建子agent。

源级链路已核对：显式generation.evaluation固定NLI模型与政策；实际所引片段逐claim支撑、有限实体/量/极性守卫和NLI分项；独立Embedding只提供query/answer相关性信号，不能充当事实证明。reference双向有限claim覆盖防止只比较整体字符串。未知/任一用例不通过有额外发布阻断，不被平均通过率稀释。报告和固化重新核验当前授权/模型/来源，管理摘要去除case和Run标识。不能将此称为一般真理保证或生产准确率。

A真实NLI证据表明支持改写/否定/数字/实体关系可区分，但“保修/质保服务”合法同义例只有约0.48蕴含而被弃权，无关天气被错判为矛盾。分数并非校准真值概率。B人工20挑战4支持/16反例符合预期，只说明该集合，不能当随机质量估计。

## 独立未见挑战：首次发现需收口问题

H另用未见合成文本实际运行7例，未复用B数据；source/query/answer/reference、实际模型分项与耗时完整见h-independent-challenges-initial.json和h-independent-initial.log，执行脚本h-independent-challenges.py。1个新18个月支持通过；否定、条件遗漏、无限范围扩张被拒绝。但发现3个真实误放，已立即通知父agent，当时不可冻结为本批已通过，修复情况见后文：

1. 任意中文命名关系：“蓝鲸设备18个月，白鹭设备24个月”被生成成“蓝鲸设备24个月”，NLI误支持且原有限合成实体守卫未涵盖。
2. 同引用片段同时有“设备保修24个月”和“设备保修12个月”，只选择最支持的一句而忽略同主题冲突。
3. 无连接词的双意图问句“设备保修多久是否免费维修？”只回答24个月仍通过，原多意图检测只覆盖显式并列标记。

父agent已接管修复；原始输入和首次实测结果保持不变。修复后H用新进程原样重跑7例，7/7与预期相符：18个月支持仍通过；任意命名错关系变failed、来源同主题量冲突变unknown、隐式双意图变unknown；其余否定/条件遗漏/范围扩张继续拒绝。额外第8个问题指名蓝鲸但答案省去主体、误用白鹭24个月的例子，也被QUESTION_SUBJECT_NOT_LITERAL_SUPPORT拒绝。未降低模型阈值或更换成功案例。证据h-independent-challenges-final.json、h-query-subject-omission.json和h-independent-final.log。无关句可能被小模型误判矛盾，来源冲突判定必须限定同主题/实体/关系，不能无差别把任何句高矛盾分数当冲突。

## 已实际查看的产品图

H已实际查看并另存h-initial-observed-model-policy.png：目录是固定官方6层多语NLI、512完整pair不截断/CPU/单pair形状/8位分数，页面明确“固定配置不等于评分通过”。已查看并另存h-initial-observed-capture-metadata.png：真实Qwen回答绑定生成/检索模型与新evaluation；来源预览有实际NLI蕴含约0.9939、矛盾约0.0016、问答余弦约0.6927、scope duration、reference尚未评测等证据；未复制引用正文到评测元数据。

这些是父首次UI运行时的局部图，对应初始policy摘要62774e...；不替代完整UI、修复后政策或最终候选。完整主线与负向产品图仍待父agent运行完成后复核。修后独立挑战政策摘要为1cf0c87b9bd2613c4474d3cb59a3ed88bd9c5d891c6254bc9fdb4c5825ba6021。当前不冒称UI/固定候选全部通过。最终Console39仍16有界/23部分，181编号不变，R2整体未完成。


修复后集成正向图已实际查看并单独保留h-observed-positive-report.png和h-observed-positive-release.png：同Agent faithfulness-ui-1793952453414@1，固定policy 1cf0c87b...a6021与NLI model3339822b...49e58；来源runtime-quality-v1、scope v5，选定/已验证/通过1/1/1；实际子Run run_6dfb418429ea4932981c、报告quality:b027ad4d-4b9e-4f10-8ed4-20917bd6d1c7；逐claim引用[1]及来源hash可见，事实/引用100%、reference双向语义约99.4%、相关余弦0.693。文案明确百分数不是通用事实正确率/校准置信度。持久版本列表同Agent@1 published100%，证明正向已接Console权威闸门。阴性产品分支和最终组合仍由父继续，H尚未据此宣称全部UI通过。


## 最终独审结论

H已实际查看并另存h-observed-negative-report.png、h-observed-negative-publication.png及h-observed-no-match.png，另实际查看撤权后旧报告图。阴性报告同一policy/model，选定1/已评测1/通过0；来源支持与reference等价虽高（reference约99.4%、余弦0.533），由于问句目标不被有限政策识别，实际结果unknown并明确不能通过，证明没有靠自身reference相等或平均分掩盖弃权。该case真实子Run run_bf120992f15649638ee7；其新quality引用在发布页权威重验被阻断，不替代已保存的正向引用。无命中图显示未调用生成、实际0输入/0输出token和空阶段；固定评测配置并不冒称评分通过。撤权旧报告不能继续通过发布。

父实际UI日志mainline-ui-integrated.log为1/1通过（约208.86秒），业务步骤只通过DOM；H已核对正向报告、实际子Run、持久100%与阴性发布阻断图，不以截图局部代替脚本全链断言。源级独审和8项独立实际挑战已完成，初始3个误放已收口，未发现本批代表性本地主线的剩余阻断。最终组合、固定候选/构建与资源清理由父agent继续统一记录，本报告不提前声称它们通过。

本结论只适用于固定真实NLI/Embedding/生成模型、有限单主题本地合成政策。任意事实、开放问句、复杂主体/条件、多跳、单位换算和模型误判仍可能导致误拒或漏判；不能宣称生产准确率、普遍事实正确或R2整体完成。后续复测必须保留初始失败，不能用本次修复后的成功替换历史观察。H生产文件始终只读，独立临时脚本已清理，所有权交回父agent，可冻结本报告。
