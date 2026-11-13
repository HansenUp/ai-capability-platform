/** Bounded stage metadata: never accepts source bodies as ranking evidence. */
export interface RagStageRow {chunk_id:string;ordinal:number;score:number;rank:number}
export interface RagStages {bm25:RagStageRow[];vector:RagStageRow[];fusion:RagStageRow[];rerank:RagStageRow[]}
export function parseRagStages(value:unknown,documentId:string,neural=false):RagStages {
 if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).sort().join(',')!=='bm25,fusion,rerank,vector')throw new Error('检索阶段证据不完整');
 const result={} as RagStages;
 for(const key of ['bm25','vector','fusion','rerank'] as const){
  const rows=(value as Record<string,unknown>)[key];if(!Array.isArray(rows)||rows.length>8)throw new Error('检索阶段候选越界');
  const seen=new Set<string>();result[key]=rows.map((item,index)=>{if(!item||typeof item!=='object'||Array.isArray(item))throw new Error('检索阶段条目无效');const r=item as Record<string,unknown>;if(Object.keys(r).sort().join(',')!=='chunk_id,ordinal,rank,score'||!Number.isInteger(r.ordinal)||Number(r.ordinal)<0||Number(r.ordinal)>146||r.chunk_id!==documentId+':'+r.ordinal||r.rank!==index+1||typeof r.score!=='number'||!Number.isFinite(r.score)||(!(neural&&key==='rerank')&&r.score<=0)||seen.has(String(r.chunk_id)))throw new Error('检索阶段排序或分数无效');seen.add(String(r.chunk_id));return r as unknown as RagStageRow;});
 }
 return result;
}
