export interface Part {status:'measured'|'estimated'|'unknown';tokens:number|null;source:string}
export interface Meter {schema:'actual-request-context-v1';scope:string;complete:boolean;total:Part;partitions:Record<string,Part>;unknown_reasons:string[]}
export function contextMeterView(value:unknown):Meter|null {
 if(!value||typeof value!=='object'||Array.isArray(value))return null;const m=value as Meter;
 const text=(v:unknown)=>typeof v==='string'&&v.trim().length>0&&v.length<=256&&!/[\u0000-\u001f\u007f]/.test(v);
 const part=(p:Part)=>!!p&&typeof p==='object'&&!Array.isArray(p)&&['measured','estimated','unknown'].includes(p.status)&&text(p.source)&&(p.status==='unknown'?p.tokens===null:Number.isSafeInteger(p.tokens)&&Number(p.tokens)>=0);
 if(m.schema!=='actual-request-context-v1'||!['openai-logical-input','synthetic-mock-adapter-input','platform-visible-input-only'].includes(m.scope)||typeof m.complete!=='boolean'||!part(m.total)||!m.partitions||Array.isArray(m.partitions)||!Array.isArray(m.unknown_reasons)||m.unknown_reasons.length>100||m.unknown_reasons.some(x=>!text(x)))return null;
 const keys=['system','skills','tools','retrieval','history','memory','framing'];if(Object.keys(m.partitions).length!==keys.length||keys.some(k=>!part(m.partitions[k])))return null;
 if(!m.complete&&m.total.status!=='unknown')return null;
 if(m.complete&&(m.total.status==='unknown'||keys.some(k=>m.partitions[k].status==='unknown')||m.unknown_reasons.length>0))return null;return m;
}

export function contextBudgetView(value:unknown):{max_input_tokens:number|null;limits:Record<string,number>;require_complete:boolean}|null {
 if(!value||typeof value!=='object'||Array.isArray(value))return null;
 const v=value as Record<string,unknown>,positive=(n:unknown)=>typeof n==='number'&&Number.isSafeInteger(n)&&n>=1&&n<=2000000;
 if(Object.keys(v).some(k=>!['max_input_tokens','limits','require_complete'].includes(k))||typeof v.require_complete!=='boolean'||(v.max_input_tokens!==null&&!positive(v.max_input_tokens))||!v.limits||typeof v.limits!=='object'||Array.isArray(v.limits))return null;
 const limits=v.limits as Record<string,number>,parts=['system','skills','tools','retrieval','history','memory','framing'];
 if(Object.entries(limits).some(([k,n])=>!parts.includes(k)||!positive(n)))return null;
 return {max_input_tokens:v.max_input_tokens as number|null,limits,require_complete:v.require_complete};
}
