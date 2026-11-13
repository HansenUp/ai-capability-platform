# R2产品闭环＋关键架构缺口：本小批验收（2026-11-06）

**本小批完成，本地合成验收通过。** 范围是候选基线收口、模型版本发布约束、知识/数据授权挂载、上下文计量契约；不是R2全部完成。保留R0–R9路线，Console39项的16项有界/23项部分分类继续保留，不由测试数推算完成率。真实业务、付费模型、生产部署、提交推送均未执行。

## 交付与可体验链

1. 四步搭建中读取当前签名用户授权的知识/数据目录，选定`kind/resource_id/version/sha256`，显式保存；资源不是tools列表，未知/撤权不伪装为空成功。资源版本内容不可更新，元信息来源为显式本机合成库、固定internal等级；无生产索引/连接器承诺。
2. 发布时再次核验本人资源权限与确切摘要，新真实模型必须有显式pin和可信原子准入协议；没有协议、缺锁、未知原生Harness或明显可变标签时拒绝。旧快照只读盘点、不静默改写；无锁旧真实版本默认拒绝执行，只有dev显式legacy可标未验证兼容，不能豁免新发布。
3. 正式Run使用同一资源版本内容、同一模型部署/版本/路由摘要。实际LiteLLMHarness请求由本机HTTP原子模型替身承接，检查后到POST间也不能静默改用另一版本；当前HTTP客户端自己重验目标元信息，主模型/摘要调用受Run作用域约束，禁未验证回退。
4. 模型请求前统计实际完整提示、内联/已加载Skill正文、工具Schema、历史及挂载/检索内容；来源标estimated/unknown，native隐藏输入/媒体未知为null。正式调试和Run详情展示分区；总量与分区独立取整差异说明明确。可选总量/分区预算超限拒绝请求，受约束配置禁止未经计量的辅助LLM调用，未知输入在打开native会话前拒绝。
5. 动态消息分区来自真实EventLog而非用户自报tool历史；初始外部消息始终history。同Run真实`output_ref`的后续`read_artifact`读回继承检索/Skill来源，未知/伪造/跨Run不继承，避免绕过分区预算。
6. 撤权、过期、摘要不符时服务端阻止后续模型请求；真实UI链已验证选择→保存→本人授权发布→固定模型/资源运行→上下文展示→撤权拒绝。UI入口为`/manage/builder`、`/manage/releases`、`/manage/debug`、`/manage/runs`。

当前模型网关原生LiteLLM配置尚无本项目更强的原子协议；因此新正式真实模型发布会被拒绝，而不是用metadata贴标签假装已冻结。正向协议仅由本机reference guard验证，未验证真实厂商不可变权重，也未部署新网关。

## 并发与独立审查收口

主agent＋最多3个子agent分工，作者定向验证后交叉独立审查，集中组合由主agent执行。本批审查/集成修复：

- 模型ContextVar不跨yield保留，防消费者泄漏/跨Task关闭失效；每次anext/aclose独立绑定。
- 根据实际LiteLLMHarness/MockHarness实例识别路径，未知native不误判为无模型；model-free作用域不能发未pin的真实LLM请求。
- Runtime与Console均加revision CAS，防发布校验中改配置/别名及迟到保存覆盖。Runtime迁移0016资源＋0017 revision，Console迁移0010_agent_revision。
- 明显latest/stable等标签不能冒充不可变provider版本；真实可信性仍依赖gateway实际执行协议。
- 修复外部tool消息伪造分区与大工件读回丢失检索/Skill来源两个预算绕过。
- 注入的模型客户端按自己实际POST目的地fresh重验，不能借全局元信息源背书另一网关。

**跨服务提交仍非原子。** Console CAS409时Runtime可能已经接受旧快照；返回明确要求读取两端、核对旧结果并新建版本，不能把409当成远端回滚或盲目重投。前三Console并发用例不替换quota；第四为隔离CAS，局部替换既存Agent的quota为只读断言，保留真实保存/发布/归属/ORM/409，未将该例冒充配额验证。

独立审查见`r2-next-model-independent-review.md`、`r2-next-context-review-20261106.md`；作者报告见`r2-next-model-version.md`、`r2-next-resource-mounts.md`、`r2-next-context.md`。

## 最终验证

| 层次 | 结果 | 本批证据目录内记录 |
|---|---:|---|
| Runtime全量 | 1215通过、0失败、10环境跳过、36 warning | runtime-full-final.log |
| Console全量 | 518通过、0失败、1 warning | console-full-final.log |
| Runtime OpenAPI | 72操作契约已含于Runtime全量；再生逐字节一致 | openapi-verification.log |
| Console/Portal单元 | 554通过 | web-unit-and-sdk-examples-final.log |
| SDK | Web示例5、Python57通过；Python/Web类型已同步生成 | 同上 / sdk-python-final.log |
| 浏览器 | 8/8通过：4实际本机核心流、4HTTP契约页 | browser-final.log |
| 静态 | 9个新增/核心模块mypy，目标生产Python/迁移Ruff通过 | mypy-final.log / ruff-final.log |
| 固定候选核心 | 11测试文件158通过；135个第一方候选模块、源码逃逸0 | candidate-reproduction-final.logs/core-tests.log及审计JSON |
| 固定候选冷启动 | Runtime0017 / Console0010迁移及独立init_db通过 | candidate-reproduction-final.json及logs |
| 固定候选构建 | 候选SDK、双端各类型/构建通过；SDK解析来自候选，Vite图无工作区源 | 同上build记录 |
| 复现工具安全 | 32通过，包括路径/链接/摘要/越界/相对输出真实子进程测试 | 工具分轨evidence |

不同层次不相加计算覆盖率。10项跳过不代表真实模型、MySQL等外部环境验收；warning含既有弃用与isolated_im重复Operation ID，本批未宣称全仓无warning或全仓mypy通过。浏览器模型端是HTTP替身，资源是本机合成权威源，JWT/JWKS、Console/Runtime与实际Harness执行路径真实；不是生产接入。

## 固定候选及证据一致性

输入候选1046文件归档，上一轮535摘要全匹配；19个历史桌面诊断文件原位保留但排除本批。最终候选1080文件，真实HEAD仍`20b4d84ad37acd55d46c7335f8efe9bfb2366fd8`/main，工作区未提交。

- 固定代码：`docs/evidence/r2-next-20261105/candidate-output-final.tar.gz`。
- 文件清单/逐文件SHA/迁移/排除项：同目录`candidate-output-final.json`。
- 完整复现：同目录`candidate-reproduction-final.json`，源码hash未变、私有临时资源清理均为true，build_skipped=false。
- 动态PROJECT_STATUS、project-state.json和本最终报告作为交付索引，明确不纳可执行候选归档；在acceptance.json与delivery-source-manifest.json单独校验，避免报告/归档自指。其他设计/分轨文档与全部可执行源码、测试、接口/SDK在归档内。
- 复现器复用已安装依赖、记录其版本/锁摘要，不网络安装；从安全解压源码导入并审计第一方来源，不能回退到当前工作区源码。浏览器在工作区执行，其代码与最终候选逐文件一致；候选内重新执行核心HTTP流程并构建双端，不将它表述成候选内另跑浏览器。

完整复现命令（在项目根执行，输出报告需新路径）：

```sh
.venv/bin/python scripts/verify_r2_candidate.py \
  --archive docs/evidence/r2-next-20261105/candidate-output-final.tar.gz \
  --manifest docs/evidence/r2-next-20261105/candidate-output-final.json \
  --dependencies-root /Users/mahansen/Work/ai-platform/ai-capability-platform \
  --output-report /tmp/r2-candidate-recheck.json
```

## 失败历史与修复保留

- 2026-11-06状态核查95通过/1失败：撤权回调原写在DoneEvent之后，Runner会关闭生成器因而未执行。改为把真实结束事件交给Runner前撤权，并增加回调一次/目录清空断言，保留失败/仅一次模型请求/仅一次run_turn；过期测试固定admission后跨expiry，避免秒边界竞态。
- 首轮Runtime82失败/1116通过/10跳过：旧明确无模型的脚本适配器未声明Mock类型及若干旧event键集；显式补合成基类、保留能力/权限/异常/预算断言，摘要与真实LiteLLM别名补pin正向夹具，不开全局legacy。真实stdio缺原子pin的旧“允许发布”预期改为先验证allowlist，再明确pin拒绝，不伪装为Mock。最终重跑全Runtime得到1215通过。
- 浏览器首轮6通过/2失败为HTTP目录夹具缺dataset来源/等级字段；完善夹具并保留身份/保存/拒绝断言，最终8通过。
- 第一次固定候选核心测试body已完成，但相对审计日志目录在子进程工作目录错位导致整体验收FAIL。保留`candidate-reproduction.json`和旧output归档；修复路径绝对化并加真实子进程回归后重新固定final候选，只tool/tests/工具说明三处变化。最终全流程PASS，不覆盖首次失败。

## 保留边界与下一批

本批不实现共享工件后端/异节点大工件恢复：当前本地目录单机限制仍存在，恢复契约已明确，不能拿既有SIGKILL窗口代替。完整预算UI、Agent并发、严格输出Schema属④；正式Run显式授权/脱敏固化→版本化数据集→评分回归→统一质量报告→发布证据属⑤；Console39项逐条完整视觉/异常验收属⑥。R3–R9路线不改、不自动扩域，不承诺总体完成日期。真实业务/付费模型/生产部署继续不执行。
