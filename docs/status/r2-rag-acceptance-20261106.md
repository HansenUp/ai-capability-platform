# 本地合成RAG主线统一验收（2026-11-06）

结论：本地合成RAG主线完整通过；八角色三槽交付与统一集成验收完成，R2整体仍未完成。

本批按八角色三槽完成A入库、B检索执行、C质量、D知识产品页、E挂载来源、F真UI、G安全、H独立主线复核；父agent负责共享授权/执行、迁移0020、SDK及统一集成。角色报告r2-rag-a至h，具体分工见docs/design/r2-rag-eight-agent-plan-20261106.md。

同份合成TXT经真实文件选择上传→事务解析切分与索引→权限检索→Builder显式固定挂载与保存→0%评测白名单候选→正式Run问答及来源→来源摘要预览/显式固化→私有集冻结→真实子Run检索回归→权威报告与发布重验→持久100%放量，已由真实UI证明，无API/DB业务代办。无命中同Agent另Run正确完成且0来源；知识停用后旧Run内容读取拒绝，旧报告不能再次放量。原纯文本双版本/回滚审计及工具审批分支亦复验通过。

范围仅dev/SQLite/签名合成人类身份、UTF8 TXT≤64KiB、512字符/64重叠切分、单固定文档top_k≤3、关键词重叠检索和model-free抽取答案。服务开关默认关闭，低质量阈值只显式合成夹具；部署默认阈值未变。不是BM25/向量/Rerank、真实模型生成、召回率/faithfulness/通用DLP评测或生产知识平台；更新文档重新上传并重新挂载评测。Console39仍16有界/23部分，181编号不变，R2整体未完成。

本批消除：原formal拒绝所有检索来源、缺少上传索引产品入口、挂载来源与质量交接；当前ACL/索引完整性在消费/内容读取/持续流逐帧/固化冻结/回归报告发布重验；未知上传和授权写保留锁及显式读回/本人ACK。独立审查发现并修复文档ID变更沿用旧ACL和持续流撤权后内容发送窗口，安全9项通过。

真实UI证据：docs/evidence/r2-rag-20261106/mainline-ui-final.log、rag-mainline-ui.json、mainline-quality-ui.json、mainline-approval-ui.json。来源/质量/实际发布行/无命中/撤权图分别见shots/rag-formal-sources.png、rag-quality-report.png、rag-persisted-release.png、rag-no-match.png、rag-revoked-report.png。H实际看图；viewport截图各证明对应局部，不替代完整UI断言和持久读回。

失败历史保留：初次缺浏览器模块路径；实际第二轮select无障碍名称；第三轮复用DB同名文件定位冲突；第四轮不存在“灰度100%”文案等待。修复为显式select aria-label、owner管理documentId和真实发布列表行读取，不降低业务断言。OpenAPI初检7个新端点因默认profile关闭503失败，扩展既有契约夹具使用显式RAG开关和真实RSA签名身份后122通过，未绕过认证。

原纯文本UI测试首次组合重跑忘设其evidence override，刷新了上批2份JSON和3张截图；已复制本批目录，原目录artifact-refresh-note.json说明刷新来源。上批原日志与验收报告未改，不把刷新附件冒充原始Run ID。后续运行显式指定本批独立目录。

未提交、推送，未连接真实业务、付费模型或生产。最终数字/服务清理/固定源校验见本报告末节及本批acceptance.json。

## 最终集中验收

- 新数据库真实UI3/3；页面权限/异常14文件64/64，分别计证。
- Console全量647通过；Runtime本批与相关98通过/2环境跳过，消息流13通过，API契约122通过。未重跑全Runtime，历史数字不冒充当前。
- 前端单元708通过；SDK Python及候选校验器90通过；变更模块Ruff和mypy通过。
- 固定1278文件、41核心测试文件：614通过/2环境跳过/6已知mark与弃用警告；第一方模块来自候选，工作区来源逃逸0。Runtime0020、Console0010_agent_revision迁移与init_db冷启动通过，SDK/Console/Portal类型及构建通过，无skip-build。
- 相对前批冻结输入33修改/35新增/0删除，19历史桌面诊断保持排除。候选源码摘要与工作区最终核对0差异；动态交付报告/全局状态不入自指源码哈希。
- 三套自有fixture共9端口已关闭，合成令牌、数据库和启动缓存目录移除；初次端口绑定受限留下的空目录亦移除。冻结候选复现临时目录自动清理，归档保留/private/tmp/r2-rag-20261106-candidate.tar.gz。

机器汇总：docs/evidence/r2-rag-20261106/acceptance.json。九步映射：docs/status/r2-rag-map-20261106.json。没有本地有界代表场景的未解决主线阻断；真实模型/向量/更多文件格式/生产连接器等属于明确保留范围。
