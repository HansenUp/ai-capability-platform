# R2第二轮核心增量验收（2026-11-05）

结论：**本轮核心增量本地合成验收通过，R2整体尚未完成。** Console39项现为16项有界实现、23项部分实现；不能从通过的测试数推算原型完成比例。原型8域44模块181项及原始文件SHA256不变。

## 已实现与可交互入口

| 入口 | 本轮能力 |
|---|---|
| `/manage/builder` | 人设模板、输出提示、已有上下文/预算配置；真实工具/Skill授权选择、manifest依赖与保存摘要重验 |
| `/manage/draft-debug` | 未发布快照冻结、隔离MockHarness执行、SSE/工具/usage、显式ACK/未知对账、私有合成样例 |
| `/manage/lifecycle` | 发布/下线/管理员/可见范围冻结批次，逐项确认、执行、观察和ACK；未知不自动重投 |
| `/manage/approvals` | 受限他人队列、持久逐对象预演、服务端截止/倒计时、过期拒绝/显式expire、授权历史 |
| `/manage/tenant`、`/manage/audit` | Agent配额、治理组/成员、实际管理员归属；审计时间筛选/详情前后值/防公式CSV |
| `/manage/runs` | 七状态十四合法转移图与真实路径、事件/幂等字段、受限最新检查点恢复、有限JWT自动定时/历史 |
| `/manage/recovery` | 双管理员资格核验、显式单次隔离演练、本人历史/结果；未知保持锁定 |

主agent已挂载新路由与生命周期；Runtime入口按当前签名身份执行可见范围校验，下线仅阻止新Run，保留在途和历史授权。Runtime快照409恢复必须重读同租户摘要完全一致，不接受不同不可变配置。上述页面需对应本机dev profile；默认关闭的执行能力不因存在页面而自动开启。

## 最终验证

| 验证层 | 结果 | 证据 |
|---|---:|---|
| Runtime全量 | 1075通过、10依环境跳过、0失败；36 warning | `runtime-full-final.log` |
| Console全量 | 501通过、0失败；1 warning | `console-full-final.log` |
| Runtime OpenAPI契约 | 66通过（已含在Runtime全量，不能重复累计） | `runtime-contract-final.log` |
| Console/Portal Web单元 | 532通过 | `web-unit-final.log` |
| 浏览器 | 15通过，0失败/跳过 | `browser-final-15.log` |
| Python SDK | 57通过 | `sdk-python-final.log` |
| Web SDK | 示例5通过、生成类型tsc通过 | 前轮专项证据/`sdk-web-types-check.log` |
| Console/Portal | 各自vue-tsc与Vite构建通过 | `*-build-final.log` |
| 静态与契约 | 11新模块mypy、目标Ruff、OpenAPI重复生成逐字节一致、SDK Python/Web类型再生、diff检查通过 | `mypy-final.log`等 |
| 冷迁移/启动 | 全新SQLite Runtime至0015，Console至0009_recovery_drills；两端init_db通过 | `../r2-run-console-20261105/r2-{cold-migrations,initdb-cold}.*` |

浏览器中3项核心流使用实际Console、签名本机Runtime和合成工具：未发布草稿执行/ACK/样例；批次发布→下线；他人审批/预演与历史。目录、治理、Run诊断及演练产品页主要为HTTP契约测试；不冒充所有依赖真实联通。单独真实进程演练证据见下节。10项环境跳过不视为MySQL/生产基础设施验收。warning包含既有弃用和isolated_im重复Operation ID；本次没有宣称全仓无warning。

## 真实隔离恢复实测

固定脚本只创建本轮自己的Redis容器、JWT/JWKS、SQLite及两个现有Runtime Worker子进程。真实SIGKILL持租约Worker后，另一实例 **3.485秒** 接管；epoch1→2，seq1..15连续，工具调用和效果均为1。真实RS256验签/JWKS读取3次。另一次SIGTERM取消测试证明finally清理：自有Worker退出、Redis删除、令牌删除均为true。日志为 `recovery-drill.json`、`recovery-cancel.json`。

此证据仅覆盖合成工具效果已落账后的故障窗口，不推断所有崩溃窗口或生产恢复SLA。Console演练入口的授权/持久化/子进程调用由专项9测试和页面2交互测试验证；本轮未再通过产品API启动第三次真实演练，页面HTTP证据与脚本真实进程证据分层记录。

## 首轮失败及修复

首次完整回归为6失败/1538通过/10跳过，保留 `backend-initial.log`，不隐藏失败历史。修复后分别全量重跑Runtime和Console并得到上表结果：

- 外租户测试改为每例唯一fixture，保留拒绝与空目录断言，防既有合法foreign Agent干扰。
- 迁移head断言随真实0015/0009更新，保留旧数据/字段/索引/降级断言，并新增R2表共存验证。
- 发布恢复夹具提供真实匹配摘要；新增不同摘要409且禁止发布回归，保留不可变语义。
- 严格鉴权/default-off API契约建立真实签名IdP与完整dev profile；源路由声明准确422 union并再生OpenAPI，不跳过接口、不忽略503、不削弱not-a-server-error和schema检查。

## 仍未完成与后续顺序

1. 知识/数据独立授权目录、版本挂载与执行重验；现有knowledge/data工具分组不能替代。
2. 实际上下文分区Token、Agent并发、严格输出Schema与原型细节布局；提示词要求不等于Schema执行约束。
3. 统一发布质量/回归证据和正式Run共享评测固化；私有草稿样例不等于正式数据集。
4. 组织树/正式IdP生命周期/模型版本漂移、可信费用、跨重启生产调度、正式保留策略仍有跨域依赖。当前成本未知、治理组不授JWT角色、有限自动定时重启必须重新授权、未知不重投。
5. 继续按39项逐条视觉/权限/失败/过期/未知验收；当前不切换R3，更不部署。

工作区仍为main上的未提交候选；保留历史桌面与金额/体验改动。未提交、未推送、未接真实业务、未调用付费模型、未生产部署，未留下新的长期后台任务。

## 复现与证据

核心命令：`.venv/bin/python -m pytest services/runtime/tests -q`；`.venv/bin/python -m pytest services/console-api/tests -q`；`node --test apps/console-web/tests/*.test.mjs apps/portal-web/tests/*.test.mjs`；提供现成本机Playwright路径后 `node scripts/verify_s12_browser.mjs --r2-console`。脚本显式创建本机夹具服务与临时签名凭据并负责清理。需要允许本机端口。

最终证据目录：`docs/evidence/r2-completion-20261105/`，机读结论 `acceptance.json`，源码与验收文档摘要 `source-manifest.json`。已有分轨报告和准确冷迁移命令保留。代码类型生成使用项目现成Python生成器与本机openapi-typescript；pnpm包装进程等待时已终止，仅替换为已安装二进制，没有安装依赖。
