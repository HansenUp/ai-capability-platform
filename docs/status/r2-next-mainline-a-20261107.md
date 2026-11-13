# A：R2下一批主线核对与最小任务建议

日期：2026-11-07。范围：当前工作区静态源码与既有验收证据核对；未起服务、未运行浏览器、未修改生产代码或全局状态。本报告不代表新候选运行验收通过。

## 结论

现有创建→调试→固化→实际回归→发布/灰度→审批/运行治理已有有界闭环，不能按旧文档较早批次将其重新记为未实现。当前最明确、可在本地独立消除的主线缺口是：已打开的草稿编辑页缺少用户读取基线的比较并交换，后保存的旧表单会静默覆盖他人已保存修改。应先修复该配置一致性问题，再做组合回归；新增对话式Builder仍按R2+计划推进，当前提前统一安全保存契约。

## 用户顺序链路核对

| 页面/用户操作 | 当前后端结果与可用性 | 阻断或限制 | 最小依赖与验收出口 |
|---|---|---|---|
| 列表→新建→四步配置 | AgentBuilder.vue提交POST /agents；Console校验执行约束、挂载授权、归属/配额后保存真实草稿 | **P1：旧编辑页顺序保存会静默丢更新**；详情见下节 | GET返回revision，保存携带expected_revision，服务端原子CAS；冲突保留本地编辑并给只读重载出口 |
| 授权工具/Skill/资源选择 | capability_catalog.py提供目标版本与当前用户绑定目录；资源保存/发布/执行继续重验 | 合成源/本地范围；目录结果不是永久授权，完整生产连接器仍R3 | 保持既有鉴权；CAS改动兼容资源挂载保存，不以此扩完整网关 |
| 已保存草稿→隔离调试 | DraftDebug.vue读取摘要、登记attempt、显式执行；可读取持久事件与真实隔离Run | Mock范围有限；真实隔离草稿禁止Skill及若干组合；这是明确拒绝范围，非发现的回归 | CAS更新后调试始终读取最新服务端快照；旧摘要登记应继续拒绝 |
| 输入/审批→原Run续跑 | DraftRunLifecycle.vue支持原Run输入、续跑、取消；审批用既有工作台；命令回执与Run终态分离 | 当前一次交互/单合成写有界，多轮/混合链未整体支持 | 本批维护旧链不退化，不能靠放宽来源验证宣称组合已实现 |
| 完成Run→显式固化 | draftQualityHref/Run质量交接提供真实来源；quality/interactive_evidence.py、write_evidence.py严格验证 | 多来源/多轮与一般语义质量仍保留，未发现应立即删除的保护 | 保留不支持/unknown拒绝；旧测试与新CAS候选组合回归 |
| 固化→新回归→权威报告 | 已有新子Run实际重放、写Run新异人审批、来源严格重验 | 每次新写不可复用旧许可；广泛provider/生产效果未验 | 使用既有治理回放代表场景，不引入模型扩展抢主线 |
| 质量→发布/灰度/回滚 | AgentLifecycle.vue检查结构/评测，显式确认；服务端质量闸门和发布expected_digest已有 | 新草稿保存CAS不能使旧质量报告或过期发布确认继续有效 | 冲突失败不改变草稿；成功保存后旧摘要发布拒绝，发布不可变版本保护保持 |
| 运行详情→诊断/恢复/定时/审计 | Runs.vue使用权威Run事件、checkpoint恢复、未知写锁与原请求对账；Console审计包含前后摘要 | 异节点共享工件、生产组织/调度/真实竞争仍外部依赖 | 本批不扩大生产范围；变更草稿的审计应与成功CAS一致，冲突不产生成功写记录 |

当前链路证据参考：docs/status/r2-governed-replay-acceptance-20261106.md及其acceptance.json为上一批有界事实；docs/status/r2-isolated-quality-acceptance-20261106.md、r2-functional-acceptance-20261106.md为相应历史子链。本文不把这些证据当作新源码通过证明。

## P1：草稿编辑缺少用户基线CAS

源码证据（核对时工作区）：

- services/console-api/src/console_api/main.py：_view()未返回revision；AgentDraft未定义expected_revision；create_draft()每次重读当前行，然后直接替换system_prompt/model_alias/harness/config。
- services/console-api/src/console_api/db.py：AgentVersion已有revision及SQLAlchemy version_id_col，能保护同一事务读取后发生的并发修改；它不能识别提交请求来自更早打开的页面。
- apps/console-web/src/console-client.ts：AgentVersion未定义revision。
- apps/console-web/src/views/AgentBuilder.vue：load()读取草稿后只保留本地配置；save()的payload不携带读取时revision。
- apps/console-web/src/views/AgentLifecycle.vue：editDraft()和saveDraft()同样没有读取基线revision。

可复现步骤：同租户同授权Agent的两个编辑页A/B均读取草稿v1；A修改提示词并保存成功；B仍基于旧表单只修改名称并保存。当前POST读取的是A保存后的数据库行，ORM版本检查匹配当前revision，随后B完整旧配置覆盖A提示词。两次成功为顺序事务，无需并发竞争条件。该结论由请求结构和服务端写入路径直接确定；本任务未执行HTTP动态复现。

建议契约：新增可选expected_revision，0表示仅创建不存在目标、正整数表示必须匹配现有草稿revision；省略仅为旧客户端兼容。读取接口返回revision。新四步与生命周期编辑入口均保留目标Agent/版本对应基线，切换目标不误用原revision；409保留本地编辑并要求重新读取/合并，不视作未知写结果、不自动重试。资源挂载保存继续通过原安全通道。

验收最低要求：两个旧编辑者顺序提交第二个409；首次创建重复0返回409；合法当前revision更新成功并递增；越权/跨租户不因revision泄露额外信息；已发布版本仍拒绝；没有expected_revision的旧客户端兼容；前端保存携带正确目标基线，冲突后本地编辑保留且能明确重载。新API证据与真实UI代表链由父agent集中记录。

## 本批边界与后续

本批CAS是R2已有创建编辑主线的最小修复，也是REQ-AGENT-BUILDER-001共享服务契约的前置准备，不等同Builder实现。多轮/组合来源需要独立契约、状态与质量设计；不因用户要求加速而绕过逐轮授权、幂等、未知结果和质量闸门。原型181编号与Console39旧统计保持，R2整体仍未完成。

本任务只交付本报告，无源码变更、测试通过数、临时进程或新增外部访问。
