/** Explicit form metadata edits; exact mode leaves complete advanced JSON intact. */
export type BuilderMetadata={name:string;icon:string;department:string;owner:string;groups:string[];roles:string[];allowlist:string[]};
export function applyBuilderMetadata(config:Record<string,unknown>,before:BuilderMetadata,after:BuilderMetadata,enabled:boolean,newForm:boolean):Record<string,unknown>{
 if(!enabled)return config;
 const result={...config};
 for(const [key,fields] of [['presentation',['name','icon','department','owner']],['release_scope',['groups','roles','allowlist']]] as const){
  const changed=fields.filter(field=>newForm||JSON.stringify(before[field])!==JSON.stringify(after[field]));
  if(!changed.length)continue;
  const previous=config[key];if(previous!==undefined&&(!previous||typeof previous!=='object'||Array.isArray(previous)))throw new Error('已有'+key+'格式不兼容，未覆盖；请核对高级配置。');
  const next={...(previous as Record<string,unknown>|undefined)};
  for(const field of changed)next[field]=Array.isArray(after[field])?[...after[field]]:after[field];
  result[key]=next;
 }
 return result;
}
