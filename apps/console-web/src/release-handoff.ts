import {requiresReleaseEvidence} from './lifecycle-receipt';
/** URL references are unverified hints for one exact resource, never qualification. */
export function qualityReleaseHint(query:Record<string,unknown>,agent:string,version:string):string|null {
 if(query.agent!==agent||query.version!==version||typeof query.quality_ref!=='string')return null;
 return /^quality:[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(query.quality_ref)?query.quality_ref:null;
}
export function releaseEvidenceBlocked(kind:'publish'|'canary',blocked:boolean,mode:string,currentPercent:number,percent:number,reference:string):boolean {
 return blocked&&requiresReleaseEvidence(kind,mode,currentPercent,percent,reference);
}
