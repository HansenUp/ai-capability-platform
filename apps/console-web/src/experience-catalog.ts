export type ExperienceProfile = "governance" | "analytics" | "scenarios";
export const profileNames:Record<ExperienceProfile,string>={governance:"平台管理与治理",analytics:"经营查询与对比",scenarios:"三大业务场景"};
export const experienceCatalog = [
  {id:"agents",group:"建设与治理",name:"Agent 配置与发布",description:"创建草稿、版本比较、评测闸门、灰度与回滚。",route:"/manage/agents",profile:"governance",steps:"编辑配置 → 保存草稿 → 核验评测 → 显式发布"},
  {id:"evaluations",group:"建设与治理",name:"数据集与评测中心",description:"勾选合成用例、保存冻结、执行评测、查看历史与版本差异。",route:"/manage/evaluations",profile:"governance",steps:"选择用例 → 保存与冻结 → 评测执行 → 比较结果"},
  {id:"data",group:"建设与治理",name:"数据视图与授权",description:"视图注册、双人审核、策略绑定、撤权和受限明细查询。",route:"/manage/data-views",profile:"governance",steps:"注册清单 → 审核发布 → 精确授权 → 查询"},
  {id:"skills",group:"建设与治理",name:"Skill 审核",description:"检查扫描、评测与审批状态，管理发布和吊销。",route:"/manage/skills",profile:"governance",steps:"查看包 → 核对扫描评测 → 审批"},
  {id:"business",group:"业务使用",name:"业务场景工作台",description:"通过表单体验工单总结、本人商机分析和经营摘要。",route:"/manage/scenarios",profile:"scenarios",steps:"选择场景和样例 → 确认任务 → 本人执行 → 查看结果"},
  {id:"query",group:"业务使用",name:"经营查询工作台",description:"表单完成数量、金额、均值、占比、按日分组及双窗口对比。",route:"/manage/query-workspace",profile:"analytics",steps:"选择指标 → 填写时间和口径 → 预览 → 执行 → 结果"},
  {id:"chat",group:"业务使用",name:"会话、审批与附件",description:"独立任务、显式续聊、合成附件、他人审批与本人补充输入。",route:"/chat",profile:"governance",steps:"选择身份 → 发起任务 → 处理待办 → 查看结果"},
  {id:"runs",group:"运营与运维",name:"任务与运行轨迹",description:"读取同 Run 结果、错误、事件和调用用量。",route:"/manage/runs",profile:"governance",steps:"定位任务 → 读取事件 → 排查错误"},
  {id:"operations",group:"运营与运维",name:"用量与反馈",description:"控制面计数、Trace 用量费用、可信反馈及历史评分审计。",route:"/manage/operations",profile:"governance",steps:"核对身份和来源 → 选择范围 → 只读查询；无来源时未知"},
  {id:"alerts",group:"运营与运维",name:"告警处理",description:"合成告警认领、显式处理和模拟通知历史。",route:"/manage/alerts",profile:"governance",steps:"查看告警 → 本人认领 → 处理 → 核对历史"},
  {id:"nodes",group:"运营与运维",name:"节点运维",description:"节点列表与路由；隔离节点排空、恢复和并发上限。",route:"/manage/node-control",profile:"governance",steps:"读取状态 → 登记操作 → 显式执行 → 只读恢复"},
  {id:"a2a",group:"开放接入",name:"A2A 协议工作台",description:"发现固定 Agent、登记任务、执行、读取结果和本人收口。",route:"/a2a-host",profile:"governance",steps:"发现 → 登记 → 执行一次 → 读取 Task"},
  {id:"mcp",group:"开放接入",name:"MCP 协议工作台",description:"通过受限 MCP profile 调用 Agent 并恢复原回执。",route:"/mcp-host",profile:"governance",steps:"读取能力 → 登记 → 显式调用 → 恢复"},
  {id:"im",group:"开放接入",name:"钉钉单聊入口",description:"合成消息接收去重、本人定位和跳转工作台。",route:"/im-inbox",profile:"governance",steps:"加载测试身份 → 接收消息 → 本人核对 → 工作台"},
  {id:"observe",group:"开放接入",name:"第三方观测收件箱",description:"分页读取未验证的自报用量和状态，不作为可信账单。",route:"/observe-inbox",profile:"governance",steps:"应用管理员身份 → 只读分页查询"},
  {id:"directory",group:"建设与治理",name:"租户与用户目录",description:"查看和管理平台已有的用户与角色目录。",route:"/manage/directory",profile:"governance",steps:"核对角色 → 查看目录 → 显式管理"},
] as const;

export interface ExperienceEnvironment {profile:ExperienceProfile;expiresAt:number;links:Partial<Record<ExperienceProfile,string>>;portal:string|null}
function origin(value:unknown):string {
  if(typeof value!=="string")throw new Error("环境地址无效");
  const url=new URL(value);
  if(url.protocol!=="http:"||url.hostname!=="127.0.0.1"||!url.port||url.username||url.password||url.search||url.hash||url.pathname!=="/")throw new Error("仅接受本机独立环境地址");
  return url.origin;
}
export function parseExperienceEnvironment(body:unknown,now=Date.now()):ExperienceEnvironment {
  if(!body||typeof body!=="object")throw new Error("环境未就绪");
  const value=body as Record<string,unknown>,profile=value.experience_profile;
  if(profile!=="governance"&&profile!=="analytics"&&profile!=="scenarios")throw new Error("当前环境未提供统一功能标识");
  const expiresAt=typeof value.expires_at==="string"?Date.parse(value.expires_at):NaN;
  if(!Number.isFinite(expiresAt)||expiresAt<=now||expiresAt-now>1800000)throw new Error("环境已到期或有效期无效");
  const links:Partial<Record<ExperienceProfile,string>>={};
  if(value.experience_links!==undefined){
    if(!value.experience_links||typeof value.experience_links!=="object"||Array.isArray(value.experience_links))throw new Error("环境导航无效");
    for(const [key,url] of Object.entries(value.experience_links)){
      if(!Object.hasOwn(profileNames,key))throw new Error("未知环境类型");
      links[key as ExperienceProfile]=origin(url);
    }
  }
  let portal:string|null=null;
  if(typeof value.portal==="string"){
    const url=new URL(value.portal);const base=origin(url.origin);
    if(url.pathname!=="/demo.html"||url.search||url.hash||url.username||url.password)throw new Error("门户地址无效");
    portal=base+"/demo.html";
  }
  return {profile,expiresAt,links,portal};
}
