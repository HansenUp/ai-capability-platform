import type {QualityCompatibility} from './quality-chain';
export type CompatibilityHelp={title:string;steps:string[];action:'configure'|'debug'|'verify';configHref:string|null;debugHref:string|null};
const TOOL_HELP:Record<string,{title:string;steps:string[]}>= {
 QUALITY_TOOLS_INHERITED_DEFAULT:{title:'当前版本仍继承默认工具',steps:['这不是“无工具”配置。请先核对目标用途；若只需要文本处理，在配置页明确选择“无工具”（不声明业务工具）并保存新的草稿。','保留原版本与历史报告。配置改变后，使用新候选重新调试、固化和检查兼容性。']},
 QUALITY_TOOLS_SELECTED_UNSUPPORTED:{title:'所选工具不适用当前文本回归范围',steps:['如果这些工具是业务必需，请使用支持对应工具来源的质量流程，不要为了通过检查直接删除能力。','如果本来只需要文本处理，可明确改选“无工具”并保存新草稿，再重新调试和固化。']},
 QUALITY_TOOLS_INVALID:{title:'当前工具选择格式无法核验',steps:['返回配置页核对工具选择并明确保存；此页不会自动修正配置或提升工具权限。','保存结果或回归结果未知时，先核对原请求，不要重复提交。']},
};
function targetLink(path:string,agent:string,version:string):string|null{
 if(!agent||agent.length>64||!version||version.length>32||/[\u0000-\u001f]/.test(agent+version))return null;
 return path+'?'+new URLSearchParams({agent,version}).toString();
}
/** Consume only a previously parsed and current-scope-checked compatibility receipt. */
export function compatibilityHelp(value:QualityCompatibility,agent:string,version:string,blocked=false):CompatibilityHelp|null{
 if(value.compatible||value.agent_id!==agent||value.agent_version!==version)return null;
 const code=value.reason_codes.find(k=>Object.hasOwn(TOOL_HELP,k));
 const configHref=blocked?null:targetLink('/manage/builder',agent,version);
 const debugHref=blocked?null:targetLink('/manage/debug-preflight',agent,version);
 if(code)return {...TOOL_HELP[code]!,steps:[...TOOL_HELP[code]!.steps],action:'configure',configHref,debugHref:null};
 if(value.status==='recapture_required')return {title:'当前候选需要新的执行与用例',steps:['从当前候选重新调试，核对真实结果后再明确固化用例、冻结新数据集。','旧冻结集和报告保持原样；本次说明不代表质量通过或允许发布。'],action:'debug',configHref:null,debugHref};
 return {title:'当前还不能核验兼容性',steps:['请核对当前候选、来源访问权限和已安装模型是否可用，再显式检查兼容性。','未知结果不代表没有执行；先读取原请求回执，不要新建回归或重复提交。'],action:'verify',configHref:null,debugHref:null};
}
