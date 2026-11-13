import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {qualityReleaseHint,releaseEvidenceBlocked}=await import(moduleUrl(new URL('../src/release-handoff.ts',import.meta.url)));
const ref='quality:11111111-1111-1111-1111-111111111111';
test('quality handoff binds exact Agent/version and rejects malformed or array hints',()=>{
 assert.equal(qualityReleaseHint({agent:'a',version:'1',quality_ref:ref},'a','1'),ref);
 for(const query of [{agent:'b',version:'1',quality_ref:ref},{agent:'a',version:'2',quality_ref:ref},{agent:'a',version:'1',quality_ref:'quality:bad'},{agent:'a',version:'1',quality_ref:[ref]}])assert.equal(qualityReleaseHint(query,'a','1'),null);
});
test('stale failed evidence never blocks safe0% bridge but blocks positive formal publish and promotion',()=>{
 for(const kind of ['publish','canary']){assert.equal(releaseEvidenceBlocked(kind,true,'formal',0,0,''),false);assert.equal(releaseEvidenceBlocked(kind,true,'formal',0,1,''),true);assert.equal(releaseEvidenceBlocked(kind,true,'formal',100,100,ref),true);assert.equal(releaseEvidenceBlocked(kind,false,'formal',0,100,ref),false);}
});
