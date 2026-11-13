/** Declared business tools; platform infrastructure tools are separate. */
export type ToolSelectionMode='none'|'default'|'selected';
export function toolSelectionMode(config:Record<string,unknown>):ToolSelectionMode {
 if(!Object.prototype.hasOwnProperty.call(config,'tools'))return 'default';
 if(!Array.isArray(config.tools)||config.tools.some(v=>typeof v!=='string'||!v.trim())||new Set(config.tools).size!==config.tools.length)throw new Error('工具配置无效，请修正后再保存');
 return config.tools.length?'selected':'none';
}
/** Writes the declared tri-state into config. An explicit selected list is required: never downgraded to none/inherit. */
export function setToolSelection(config:Record<string,unknown>,mode:ToolSelectionMode,tools:readonly string[]=[]):Record<string,unknown>{
 const result={...config};
 if(mode==='default'){delete result.tools;return result;}
 if(mode==='none'){result.tools=[];return result;}
 const list=[...tools];
 if(!list.length)throw new Error('已显式选择 selected，请至少勾选一个具体工具；不会自动改为 none 或 inherit');
 if(list.some(value=>typeof value!=='string'||!value.trim())||new Set(list).size!==list.length)throw new Error('selected 工具列表无效');
 result.tools=list;return result;
}
export interface ToolSelectionState {mode:ToolSelectionMode;tools:string[]}
/** Readback view of a persisted config; no client-side defaulting or reordering. */
export function readToolSelection(config:Record<string,unknown>):ToolSelectionState{
 const mode=toolSelectionMode(config);
 return {mode,tools:mode==='selected'?[...(config.tools as string[])]:[]};
}
