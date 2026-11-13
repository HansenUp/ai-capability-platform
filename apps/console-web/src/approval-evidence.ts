export interface PersistedPreview {status:string;objects:{id:string;action:string}[];object_count:number|null;truncated:boolean;checked_at:string|null}
export function persistedPreview(events:{type:string;payload:Record<string,unknown>}[],callId:string,hash:string):PersistedPreview|null {
 const event=events.filter(e=>e.type==='tool.decision'&&e.payload.call_id===callId&&e.payload.params_hash===hash).at(-1);
 const raw=event?.payload.impact_preview;
 if(!raw||typeof raw!=='object'||Array.isArray(raw))return null;
 const value=raw as Record<string,unknown>;
 if(value.params_hash!==hash||!['available','unavailable','failed'].includes(String(value.status))||!Array.isArray(value.objects)||value.objects.length>100)return null;
 const objects:{id:string;action:string}[]=[];
 for(const item of value.objects){if(!item||typeof item!=='object'||typeof item.id!=='string'||typeof item.action!=='string'||item.id.length>128||item.action.length>128)return null;objects.push({id:item.id,action:item.action});}
 const count=value.object_count;
 return {status:String(value.status),objects,object_count:typeof count==='number'&&Number.isSafeInteger(count)&&count>=0?count:null,truncated:value.truncated===true,checked_at:typeof value.checked_at==='string'?value.checked_at:null};
}
export function pendingDeadline(events:{type:string;payload:Record<string,unknown>}[],callId:string,hash:string):string|null {
 const value=events.filter(e=>e.type==='tool.decision'&&e.payload.call_id===callId&&e.payload.params_hash===hash).at(-1)?.payload.pending_deadline;
 return typeof value==='string'&&Number.isFinite(Date.parse(value))?value:null;
}
