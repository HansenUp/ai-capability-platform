export const designDomains = [
  {
    "id": "console",
    "label": "Agent Console",
    "modules": [
      {
        "id": "agents",
        "label": "Agent 列表",
        "to": "/manage/agents",
        "available": true,
        "screens": [
          "Agent 列表：状态 / Owner / 部门 / Harness / 模型组筛选、排序、批量上下线",
          "Agent 详情：人设与红线配置",
          "Agent 详情：能力挂载（Skill / MCP / 知识 / 数据集，核心预装 ≤20 计数提示）",
          "Agent 详情：模型配置与版本锁定",
          "Agent 详情：可见范围选择器（组织 / 角色 / 分组 / 白名单）",
          "Agent 详情：高级（Harness 指定、上下文预算滑杆、并发与超时）",
          "草稿 / 发布双区差异提示与未保存态"
        ]
      },
      {
        "id": "builder",
        "label": "零代码搭建",
        "to": "/manage/builder",
        "available": true,
        "screens": [
          "第一步 基础信息：名称、图标、所属部门、Owner",
          "第二步 人设：系统提示词模板、输出契约、红线策略",
          "第三步 能力：从 Skill 商店与 MCP 平台挑选，实时显示上下文占用",
          "第四步 发布范围：可见组织与角色、灰度策略",
          "右侧实时预览与表单校验"
        ]
      },
      {
        "id": "debug",
        "label": "调试台",
        "to": "/manage/draft-debug",
        "available": true,
        "screens": [
          "流式输出区（text / thinking / tool_use / tool_result 分块）",
          "工具调用轨迹时间轴，可展开入参出参",
          "上下文区块占用可视化",
          "Token 与耗时统计条",
          "一键固化为评测用例"
        ]
      },
      {
        "id": "release",
        "label": "发布与灰度",
        "to": "/manage/releases",
        "available": true,
        "screens": [
          "质量安全审核闸：机器检查项逐条过（规范 / 红线 / 试答回放）",
          "版本快照列表与版本 diff 对比",
          "灰度放量滑杆（哈希比例 + 白名单）",
          "回滚确认弹窗与影响说明",
          "发布前回归回放结果联动（未达标禁用发布）"
        ]
      },
      {
        "id": "runs",
        "label": "Run 运行记录",
        "to": "/manage/runs",
        "available": true,
        "screens": [
          "Run 列表：状态 / Agent / 发起人 / 模式 / 耗时 / 成本",
          "Run 详情：状态机图示与已走过路径",
          "事件日志表：seq / type / payload / 幂等键 / 时间戳",
          "Checkpoint 列表与「从此检查点恢复」",
          "故障演练：杀节点后 60 秒内接续，写操作不重复",
          "异步与定时 Run 创建及执行历史"
        ]
      },
      {
        "id": "approval",
        "label": "审批中心",
        "to": "/manage/approvals",
        "available": true,
        "screens": [
          "待审批队列与超时倒计时",
          "影响预演卡：逐条列出受影响对象",
          "通过 / 驳回 / 超时三种结果与后续 Run 状态",
          "审批历史与审计留痕"
        ]
      },
      {
        "id": "audit-ops",
        "label": "操作审计",
        "to": "/manage/audit",
        "available": true,
        "screens": [
          "操作审计列表与筛选",
          "操作详情与前后值对比",
          "导出与保留期说明"
        ]
      },
      {
        "id": "tenant",
        "label": "租户与成员",
        "to": "/manage/tenant",
        "available": true,
        "screens": [
          "租户信息与配额",
          "分组与成员管理",
          "角色绑定与 Agent Owner 分配",
          "可见范围批量配置"
        ]
      }
    ]
  },
  {
    "id": "portal",
    "label": "统一 AI 门户",
    "modules": [
      {
        "id": "market",
        "label": "Agent 市场",
        "to": "/chat",
        "available": true,
        "screens": [
          "Agent 卡片墙（分类 / 我的常用 / 部门推荐）",
          "搜索、筛选与收藏",
          "Agent 详情抽屉：能力说明、Owner、可见范围、近 7 日调用量",
          "外部 Agent（OpenAI 协议接入）标识"
        ]
      },
      {
        "id": "chat",
        "label": "我的会话",
        "to": "/chat",
        "available": true,
        "screens": [
          "会话历史：搜索、分组、分享、重命名、删除",
          "流式输出：逐字文本 + thinking 折叠块 + 工具卡片",
          "结构化卡片：商机表格、工单列表、审批预览",
          "运行详情面板：工具轨迹、Token、模型与 Agent 版本、Trace 跳转",
          "多模态输入：附件、图片、语音",
          "反馈控件：点赞 / 点踩 / 修正 / 举报，挂 Trace"
        ]
      },
      {
        "id": "sdk",
        "label": "Web SDK 嵌入",
        "to": "/manage/design-scope?domain=portal&module=sdk",
        "available": false,
        "screens": [
          "模拟 CRM 页面 + 悬浮球 + 侧边抽屉",
          "嵌入代码片段与 API Key 选择",
          "身份自动透传说明与调试开关"
        ]
      },
      {
        "id": "desktop",
        "label": "桌面端助手",
        "to": "/manage/design-scope?domain=portal&module=desktop",
        "available": false,
        "screens": [
          "桌面应用界面示意",
          "本地工具与文件授权",
          "断网自治与同步状态"
        ]
      }
    ]
  },
  {
    "id": "gateway",
    "label": "能力网关",
    "modules": [
      {
        "id": "catalog",
        "label": "能力目录",
        "to": "/manage/capabilities",
        "available": true,
        "screens": [
          "统一能力目录：工具（MCP）/ Skill / 知识库三 Tab 列表与行展开详情",
          "MCP Server 注册卡片：登记 + 服务端真实探活 + 激活状态（原型注册向导的有界实现）",
          "能力条目详情：元数据、input_schema、写规范标记（幂等键 / dry-run / 补偿）",
          "Agent 绑定授权（section48 core / discoverable，ADMIN）",
          "卡片双视图、被引用 Agent 影响分析与描述质量评分仍为原型差异项"
        ]
      },
      {
        "id": "discovery",
        "label": "两级发现沙盘",
        "to": "/manage/design-scope?domain=gateway&module=discovery",
        "available": false,
        "screens": [
          "主体 + Agent + 意图输入",
          "第一级：核心预装清单与 ≤20 计数条",
          "第二级：语义检索候选（相似度、权限过滤原因）",
          "本轮注入工具集与上下文占用估算",
          "发现质量看板：注入数分布、命中率、误选率"
        ]
      },
      {
        "id": "authz",
        "label": "授权判定调试器",
        "to": "/manage/design-scope?domain=gateway&module=authz",
        "available": false,
        "screens": [
          "判定输入表单与预置用例",
          "判定结果与命中策略展开",
          "决策日志与耗时",
          "四层权限对照视图"
        ]
      },
      {
        "id": "mcp",
        "label": "MCP 平台",
        "to": "/mcp-host",
        "available": true,
        "screens": [
          "MCP Server 连接器列表（协议、认证、健康、工具数）",
          "连接器详情与工具 Schema 同步记录",
          "新建连接器向导",
          "工具风险等级批量标注",
          "写操作合规检查视图（未实现 dry-run 的工具阻断）"
        ]
      },
      {
        "id": "skill",
        "label": "Skill 商店",
        "to": "/manage/skills",
        "available": true,
        "screens": [
          "Skill 卡片列表（分类、Owner、版本、引用数、成功率）",
          "Skill 详情：指令内容、依赖工具子集、评测用例、签名与来源",
          "审核四步状态机：机器检查 → 用例回放 → 人工审核 → 上架",
          "强制升级影响面分析与回放结果"
        ]
      },
      {
        "id": "knowledge",
        "label": "知识库平台",
        "to": "/manage/knowledge",
        "available": true,
        "screens": [
          "知识库列表与文档上传解析进度",
          "分段与索引配置",
          "混合检索调试器（BM25 / 向量 / Rerank 三段结果）",
          "权限过滤命中说明",
          "Knowledge API 接入说明"
        ]
      },
      {
        "id": "datahub",
        "label": "Agent Data Hub",
        "to": "/manage/data-views",
        "available": true,
        "screens": [
          "数据集列表与分级标签（public / internal / confidential）",
          "受限 SQL 视图配置：行过滤、列脱敏、只读与限行",
          "SQL 试运行控制台（显示改写后 SQL 与命中的行级安全策略）",
          "物化下载流程：授权 → 预签名 URL → 沙箱分析 → 工作区回收",
          "访问审计记录"
        ]
      }
    ]
  },
  {
    "id": "model",
    "label": "模型网关",
    "modules": [
      {
        "id": "providers",
        "label": "模型接入",
        "to": "/manage/design-scope?domain=model&module=providers",
        "available": false,
        "screens": [
          "模型列表：类型、状态、时延、可用性探测",
          "新增模型表单：端点、协议兼容、上下文长度、价格三档",
          "厂商 Key 托管状态（掩码显示）"
        ]
      },
      {
        "id": "routing",
        "label": "模型组与路由",
        "to": "/manage/design-scope?domain=model&module=routing",
        "available": false,
        "screens": [
          "模型组配置与优先级链拖拽排序",
          "能力标签路由规则",
          "熔断参数与静默期",
          "Fallback 演示：注入故障 → 流量切换"
        ]
      },
      {
        "id": "keys",
        "label": "虚拟 Key",
        "to": "/manage/design-scope?domain=model&module=keys",
        "available": false,
        "screens": [
          "虚拟 Key 列表：作用域、有效期、状态",
          "签发与轮换、吊销",
          "厂商 Key 托管与访问审计"
        ]
      },
      {
        "id": "quota",
        "label": "配额与限流",
        "to": "/manage/design-scope?domain=model&module=quota",
        "available": false,
        "screens": [
          "配额表格（可编辑）与用量进度条",
          "超限策略配置",
          "接近阈值预警列表"
        ]
      },
      {
        "id": "cost",
        "label": "成本与对账",
        "to": "/manage/design-scope?domain=model&module=cost",
        "available": false,
        "screens": [
          "成本三维视图：部门 / Agent / 模型",
          "趋势图与缓存节省",
          "月度账单与导出",
          "厂商账单对账差异列表"
        ]
      },
      {
        "id": "version",
        "label": "模型版本锁定",
        "to": "/manage/design-scope?domain=model&module=version",
        "available": false,
        "screens": [
          "版本锁定清单（Agent 版本 ↔ 模型版本）",
          "模型升级流程：回放 → 灰度 → 全量",
          "弃用公告期与自动迁移计划"
        ]
      }
    ]
  },
  {
    "id": "observe",
    "label": "观测 · 运营 · 评测",
    "modules": [
      {
        "id": "trace",
        "label": "Trace 检索与详情",
        "to": "/manage/runs",
        "available": true,
        "screens": [
          "Trace 列表与多维筛选，异常聚合置顶",
          "Span 树（agent → llm / tool / skill / retrieval / code）与耗时条",
          "Span 详情：模型参数、输入输出摘要、Token、错误栈、下游系统 Span",
          "顶部身份与版本摘要行",
          "跳转 Run、Agent、能力、审计的双向链接"
        ]
      },
      {
        "id": "logs",
        "label": "运行日志",
        "to": "/manage/design-scope?domain=observe&module=logs",
        "available": false,
        "screens": [
          "日志流与级别筛选",
          "关键字高亮与上下文展开",
          "跳转 Span / Trace"
        ]
      },
      {
        "id": "northstar",
        "label": "北极星看板",
        "to": "/manage/operations",
        "available": true,
        "screens": [
          "五个主指标卡：任务成功率、单次任务成本、时间节省、周活、安全事件",
          "趋势图与同比环比",
          "平台能力指标：交付效率、能力复用、身份贯穿、Trace 覆盖、可用性",
          "Agent Owner 视图"
        ]
      },
      {
        "id": "context",
        "label": "上下文与缓存",
        "to": "/manage/design-scope?domain=observe&module=context",
        "available": false,
        "screens": [
          "区块占用堆叠图",
          "Prompt Cache 命中率趋势与目标线",
          "历史压缩事件与压缩前后差异",
          "工具结果外置统计"
        ]
      },
      {
        "id": "alert",
        "label": "告警与远程运维",
        "to": "/manage/alerts",
        "available": true,
        "screens": [
          "告警规则列表与阈值配置",
          "告警历史与处置记录",
          "远程运维面板：指令下发与 ack 状态"
        ]
      },
      {
        "id": "eval",
        "label": "评测闭环",
        "to": "/manage/evaluations",
        "available": true,
        "screens": [
          "反馈池与一键固化为用例",
          "用例编辑：输入、上下文、期望行为、判分方式",
          "回归数据集与覆盖场景分布",
          "回放运行：进度、逐用例结果、差异对比",
          "阈值阻断发布结论与发布流程联动",
          "线上抽样回放与漂移监控"
        ]
      }
    ]
  },
  {
    "id": "identity",
    "label": "身份 · 权限 · 审计",
    "modules": [
      {
        "id": "subjects",
        "label": "主体管理",
        "to": "/manage/directory",
        "available": true,
        "screens": [
          "四类主体列表与详情",
          "凭证签发、轮换、吊销",
          "委托关系（发起用户 ↔ 执行 Agent）"
        ]
      },
      {
        "id": "token",
        "label": "Token 交换演示",
        "to": "/manage/design-scope?domain=identity&module=token",
        "available": false,
        "screens": [
          "换票器：发起用户 + 执行 Agent + 目标 audience",
          "原 Token 与下游令牌解码对照",
          "JWKS 验签结果",
          "两用户同能力的数据范围差异演示"
        ]
      },
      {
        "id": "policy",
        "label": "策略即代码",
        "to": "/manage/design-scope?domain=identity&module=policy",
        "available": false,
        "screens": [
          "策略仓库列表与版本",
          "策略内容展示与说明",
          "策略单元测试运行与逐条结果",
          "评审记录与回滚"
        ]
      },
      {
        "id": "security",
        "label": "安全管控",
        "to": "/manage/design-scope?domain=identity&module=security",
        "available": false,
        "screens": [
          "出站白名单配置与拦截记录",
          "数据分级标签管理",
          "Taint 传播演示：读取 confidential 后外发工具自动收紧",
          "密钥管理：掩码、轮换记录、不进日志校验"
        ]
      },
      {
        "id": "audit",
        "label": "审计检索",
        "to": "/manage/audit",
        "available": true,
        "screens": [
          "审计检索与筛选",
          "事件详情与 Trace 跳转",
          "导出与保留期策略"
        ]
      }
    ]
  },
  {
    "id": "node",
    "label": "节点与部署",
    "modules": [
      {
        "id": "nodes",
        "label": "节点注册表",
        "to": "/manage/nodes",
        "available": true,
        "screens": [
          "节点列表：拓扑模式、标签、分组、版本、负载、QPS、心跳",
          "节点详情与实时指标",
          "超时摘除与恢复回归状态"
        ]
      },
      {
        "id": "groups",
        "label": "分组与权重",
        "to": "/manage/nodes",
        "available": true,
        "screens": [
          "分组管理与节点归属",
          "Agent ↔ 节点组绑定与权重滑杆",
          "流量分配实时预览",
          "默认组与溢出策略"
        ]
      },
      {
        "id": "topology",
        "label": "部署拓扑",
        "to": "/manage/design-scope?domain=node&module=topology",
        "available": false,
        "screens": [
          "三拓扑切换视图与实例分布",
          "管理通道差异说明",
          "环境规划：开发测试 / 预发布 / 生产规模对照"
        ]
      },
      {
        "id": "drill",
        "label": "故障演练",
        "to": "/manage/node-control",
        "available": true,
        "screens": [
          "演练控制台与故障注入",
          "路由收敛过程动画",
          "链路可用性与恢复耗时记录"
        ]
      }
    ]
  },
  {
    "id": "arch",
    "label": "架构总览",
    "modules": [
      {
        "id": "func",
        "label": "功能与技术架构",
        "to": "/manage/overview",
        "available": true,
        "screens": [
          "功能架构（简明 + 详图）",
          "技术架构（简明 + 系统组件详图）",
          "图例：虚线框为外部系统或后续演进",
          "组件块点击跳转"
        ]
      },
      {
        "id": "links",
        "label": "核心链路与数据架构",
        "to": "/manage/design-scope?domain=arch&module=links",
        "available": false,
        "screens": [
          "核心链路图：对话 / 生产 / 节点 / 接入 / 身份 / 审批恢复",
          "逐步播放与节点跳转",
          "数据架构：存储分工与数据流"
        ]
      },
      {
        "id": "roadmap",
        "label": "建设路线",
        "to": "/manage/design-scope?domain=arch&module=roadmap",
        "available": false,
        "screens": [
          "四阶段时间轴与出口标准",
          "阶段内需求分布",
          "原型覆盖状态标注"
        ]
      },
      {
        "id": "walkthrough",
        "label": "端到端走查",
        "to": "/manage/design-scope?domain=arch&module=walkthrough",
        "available": false,
        "screens": [
          "场景一 销售助理 Agent",
          "场景二 零代码搭工单总结 Agent",
          "场景三 经营数据分析",
          "场景四 高风险写操作审批挂起与恢复",
          "场景五 第三方 Agent 接入",
          "94 项需求覆盖矩阵",
          "三类验收清单"
        ]
      }
    ]
  }
] as const;
