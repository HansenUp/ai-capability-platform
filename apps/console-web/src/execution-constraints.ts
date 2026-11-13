export function constraintInteger(value:string,max:number):number|undefined {
 if(!value.trim()) return undefined;
 const n=Number(value); if(!/^[0-9]+$/.test(value)||!Number.isSafeInteger(n)||n<1||n>max)throw new Error('须填写1至'+max+'的整数');return n;
}
export function constraintSchema(value:string):Record<string,unknown>|undefined {
 if(!value.trim())return undefined;
 const parsed=JSON.parse(value);if(!parsed||typeof parsed!=='object'||Array.isArray(parsed))throw new Error('Schema须为JSON对象');return parsed;
}

export function constraintError(errors:Record<string,string>,key:string,message:string):{errors:Record<string,string>;valid:boolean} {
 const next={...errors};if(message)next[key]=message;else delete next[key];return {errors:next,valid:Object.keys(next).length===0};
}

export function existingConstraintError(config:Record<string,unknown>):string {
 const object=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
 for(const key of ['context_metering','execution_limits','output_schema'])if(config[key]!==undefined&&!object(config[key]))return key+'必须为对象，请通过高级配置修正';
 const m=config.context_metering as Record<string,unknown>|undefined;
 const valid=(v:unknown,max:number)=>typeof v==='number'&&Number.isInteger(v)&&v>=1&&v<=max;
 if(m){if(Object.keys(m).some(k=>!['max_input_tokens','limits','require_complete'].includes(k)))return '未知上下文预算字段';if(m.max_input_tokens!==undefined&&!valid(m.max_input_tokens,2000000))return '总输入预算无效';if(m.require_complete!==undefined&&typeof m.require_complete!=='boolean')return '完整性要求须为布尔值';if(m.limits!==undefined){if(!object(m.limits))return '分区预算须为对象';for(const [key,v]of Object.entries(m.limits))if(!['system','skills','tools','retrieval','history','memory','framing'].includes(key)||!valid(v,2000000))return '分区预算字段或数值无效';}}
 const e=config.execution_limits as Record<string,unknown>|undefined;if(e&&(Object.keys(e).some(k=>k!=='max_concurrent_runs')||(e.max_concurrent_runs!==undefined&&!valid(e.max_concurrent_runs,1000))))return 'Agent并发配置无效';return '';
}
