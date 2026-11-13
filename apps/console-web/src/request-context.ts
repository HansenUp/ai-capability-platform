/** Meter and budget must describe the same latest model request. */
export function requestContextEvidence(events:readonly {type:string;payload:Record<string,unknown>}[]):{meter:unknown;budget:unknown}{
 const log=[...events].reverse();
 const request=log.find(event=>event.type==='model.request');
 if(request)return {meter:request.payload.context_metering??null,budget:request.payload.context_budget??null};
 const assembled=log.find(event=>event.type==='context.assembled'&&event.payload.schema==='actual-request-context-v1');
 return {meter:assembled?.payload??null,budget:null};
}
