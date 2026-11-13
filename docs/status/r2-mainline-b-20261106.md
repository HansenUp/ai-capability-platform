# B：真实formal主线夹具与UI整链测试

2026-11-06，第一阶段环境已交付；UI业务链测试等待主agent冻结页面接线约定后补齐，当前不能声称端到端已通过。

## 第一阶段

新增`--r2-mainline`，必须serve/browser-info/r2-next且使用正常迁移，不允许demo-no-migrations。测试profile显式QUALITY/EVAL最少1条、通过率1，仅影响该可销毁本地fixture，不改变正常部署默认策略。

既有初始化身份、目录、Mock工具和诊断Agent种子继续沿用。全部初始化seed完成、就绪metadata公布之前，切换Console formal mode并启用Runtime quality gate；浏览器之后创建的主线业务Agent必须经过真实0%白名单候选→来源Run→质量报告→放量链。初始化seed不算业务链通过证据，不预建本次主线业务对象。

启动入口`scripts/start_r2_mainline_fixture.mjs`复制已验旧harness生命周期，限定回环、私有临时SQLite、真实迁移、本地签名身份和无外部效果模型；metadata输出权限0600，包含mainline_profile并在ready前检查formal。令牌不打印。主agent独占服务启动和集中浏览器执行。

启动命令：`R2_MAINLINE_INFO=/private/tmp/r2-mainline-info.json node scripts/start_r2_mainline_fixture.mjs`。

已做node语法、Python编译与Ruff检查；未自行启动服务。UI测试将禁止page.request、路由mock或DB代办创建/发布/执行等业务步骤，只允许正常页面动作与网络只读观察断言。


## 第二阶段：全真实UI链路可运行稿

已交付`apps/console-web/tests/browser/r2-mainline-ui.test.mjs`，无route mock、page.request、API种业务或DB代办；环境token只用于UI显式认证。资源ID、末序号、配置指纹、报告引用均从可见DOM/交接链接取得；监听网络仅保留method/path/status作旁证。

两条链：①同一新建Agent v1：草稿调试及ACK→0%白名单候选→正式Run→显式来源读取/固化/冻结/候选读取→真实回归与报告→formal100%；再UI复制v2同链、回滚v1并查审计。②UI新建工具候选0%→Alice发Run→Bob查看持久预演并批准→Alice同Run回答、读取终态与一次工具执行。工具分支不冒称可获得当前纯文本质量或全量生产发布资格。

Node语法通过，集中浏览器由主agent执行。初验第一条已走过创建、草稿调试、0%发布；随后因进程加载旧heading正则（遗漏“发起人”后缀）超时，此为测试定位器问题，不作为产品阻断；磁盘最新版本已修前缀匹配，待主agent重跑。未将未完成链路记通过。


主agent最终回填：新私有数据库mainline-ui-final.log真实UI两条2/2通过。同一新Agent双版本formal质量/放量/rollback审计，工具0%独立审批分支同Run收口。无业务API/DB代办；59页面权限异常回归单列。初验标题后缀、路由未等待、错误Schema输入、刷新后立即count导致假超时已保留日志并修测试，不放宽服务端。边界见统一验收，不升级R2全部完成。
