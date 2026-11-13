/** Local guidance mirrors the isolated echo profile; server checks remain authoritative. */
export function draftMockBlockers(value: unknown): string[] {
 if(!value||typeof value!=='object'||Array.isArray(value))return ['草稿配置不可读取，请返回配置页检查。'];
 const config=value as Record<string,unknown>,reasons:string[]=[];
 if(config.resource_mounts!==undefined&&config.resource_mounts!==null&&!(Array.isArray(config.resource_mounts)&&config.resource_mounts.length===0))reasons.push('挂载的知识或数据需要正式候选运行，Mock不会读取这些资源。');
 if('synthetic_rag' in config)reasons.push('检索与生成问答需要正式候选运行，Mock不会调用检索或生成模型。');
 if(['context_metering','execution_limits','output_schema'].some(key=>key in config))reasons.push('上下文预算、执行限制或严格输出需要正式候选运行，Mock不会验证这些约束。');
 const tools=config.tools===undefined?['echo']:config.tools;
 if(!Array.isArray(tools)||tools.some(tool=>tool!=='echo'))reasons.push('当前工具清单超出本机echo试跑范围。');
 if(config.skills!==undefined&&config.skills!==null&&!(Array.isArray(config.skills)&&config.skills.length===0))reasons.push('Skill需要正式候选运行，Mock不会执行Skill。');
 const limit=config.core_tool_limit===undefined?20:config.core_tool_limit;
 if(typeof limit!=='number'||!Number.isInteger(limit)||limit<0||limit>20)reasons.push('核心工具上限不在本机试跑支持范围，请返回配置页检查。');
 return reasons;
}

/** Guidance only: the signed server snapshot and runner remain authoritative. */
export function draftRealBlockers(value:unknown):string[]{
 if(!value||typeof value!=='object'||Array.isArray(value))return ['草稿配置不可读取，请返回配置页检查。'];
 const config=value as Record<string,unknown>,reasons:string[]=[];
 const tools=config.tools===undefined?['echo']:config.tools;
 const writing=JSON.stringify(config.draft_tools)===JSON.stringify({policy:'local-synthetic-write-v1'}),interactive=JSON.stringify(config.draft_lifecycle)===JSON.stringify({policy:'local-interactive-draft-v1'})&&config.user_input===true;
 if([config.local_generation,config.draft_lifecycle,config.draft_tools].filter(v=>v!==undefined).length>1)reasons.push('本地草稿执行模式不能组合。');
 if(!Array.isArray(tools)||(!writing&&tools.some(tool=>!['echo','ticket.search','ticket.get'].includes(String(tool))))||(writing&&(tools.length!==1||tools[0]!=='ticket.close_batch')))reasons.push('真实隔离执行仅允许本地只读echo、ticket.search和ticket.get；写工具需要正式审批链。');
 if(['skills','hooks','discovery','summaries'].some(key=>{const v=config[key];return Array.isArray(v)?v.length>0:!!v;}))reasons.push('当前真实隔离执行不支持Skill、隐藏辅助上下文或人工交互恢复。');
 if(config.user_input&&!interactive)reasons.push('人工交互需要显式启用本地交互草稿策略。');
 if(config.local_generation&&(Array.isArray(tools)&&tools.length||config.synthetic_rag||config.user_input))reasons.push('独立生成不能与工具、检索或人工交互混用。');
 if(config.data_class!==undefined&&config.data_class!=='public')reasons.push('真实隔离执行仅支持公开合成输入。');
 return reasons;
}
