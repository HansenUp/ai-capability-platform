/** Display budget configuration without coercing missing or invalid values. */
export function budgetDisplay(value:unknown):string {
 if(value===undefined)return '';
 return typeof value==='string'?value:JSON.stringify(value)??String(value);
}
export function budgetControlState(value:unknown,raw:string|undefined,max=2000000) {
 const text=raw??budgetDisplay(value);
 const configured=typeof value==='number'&&Number.isSafeInteger(value)&&value>=1&&value<=max;
 const rawValid=raw===undefined||(/^[0-9]+$/.test(raw)&&Number.isSafeInteger(Number(raw))&&Number(raw)>=1&&Number(raw)<=max);
 return {text,configured,rangeEnabled:configured&&rawValid,rangeValue:configured?value:1,
  state:raw!==undefined&&!rawValid?'invalid':value===undefined?'unconfigured':configured?'configured':'invalid'};
}
export function budgetObjectCompatible(value:unknown):boolean {
 return value===undefined||(value!==null&&typeof value==='object'&&!Array.isArray(value));
}
