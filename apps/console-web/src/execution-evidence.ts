interface Event {seq:number;type:string;payload:Record<string,unknown>}
const object=(v:unknown):Record<string,unknown>|null=>v!==null&&typeof v==='object'&&!Array.isArray(v)?v as Record<string,unknown>:null;
const positive=(v:unknown):number|null=>typeof v==='number'&&Number.isSafeInteger(v)&&v>0?v:null;
export function executionEvidence(events:Event[]){
 let request:Record<string,unknown>|null=null;
 const schemas:{seq:number;status:string;hash:string}[]=[];
 const budgets:{seq:number;partition:string;used:number|null;limit:number|null}[]=[];
 let configuredConcurrency:number|null=null;
 for(const e of events){
  if(e.type==='run.created')configuredConcurrency=positive(object(e.payload.execution_limits)?.max_concurrent_runs);
  if(e.type==='model.request')request=object(e.payload.output_schema);
  if(e.type==='model.response'){
   const value=object(e.payload.output_schema),hash=value?.schema_sha256;
   if(value&&typeof hash==='string'&&/^[a-f0-9]{64}$/.test(hash))schemas.push({seq:e.seq,hash,status:request?.schema_sha256===hash&&['passed','failed','tool_turn','cancelled'].includes(String(value.status))?String(value.status):'unknown'});
   request=null;
  }
  if(e.type==='run.error'&&e.payload.code==='CONTEXT_INPUT_BUDGET_EXCEEDED')budgets.push({seq:e.seq,partition:typeof e.payload.partition==='string'?e.payload.partition:'unknown',used:positive(e.payload.used),limit:positive(e.payload.limit)});
 }
 return {configuredConcurrency,schemas,budgets};
}
