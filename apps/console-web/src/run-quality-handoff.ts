/** Resource hints only: receiving quality page must reauthorize and reread. */
export function runQualityHandoff(run:unknown,events:readonly unknown[],ready:boolean,selectedId:string):string|null {
 if(!ready||!run||typeof run!=='object'||Array.isArray(run))return null;
 const row=run as Record<string,unknown>;
 const identifier=(value:unknown,max:number):value is string=>typeof value==='string'&&[...value].length>=1&&[...value].length<=max&&!/[\u0000-\u001f\u007f]/.test(value);
 if(!identifier(row.run_id,40)||row.run_id!==selectedId||!identifier(row.agent_id,64)||!identifier(row.agent_version,32)||row.state!=='completed'||!Number.isSafeInteger(row.last_seq)||Number(row.last_seq)<1||Number(row.last_seq)>1000||events.length!==row.last_seq)return null;
 for(let index=0;index<events.length;index++){
  const event=events[index] as Record<string,unknown>|null;
  if(!event||typeof event!=='object'||event.run_id!==row.run_id||event.seq!==index+1||typeof event.type!=='string')return null;
 }
 const first=events[0] as {type:string;payload?:Record<string,unknown>};
 if(first.type!=='run.created'||!first.payload||first.payload.agent_id!==row.agent_id||first.payload.agent_version!==row.agent_version)return null;
 return '/manage/evaluations?'+new URLSearchParams({run:row.run_id,agent:row.agent_id,version:row.agent_version,last_seq:String(row.last_seq)}).toString();
}
