export interface AgentVersion {revision?:number;agent_id:string;version:string;status:string;system_prompt:string;model_alias:string;harness:string|null;config:Record<string,unknown>;eval_run_ref:string|null;canary:{percent:number;allowlist:string[]}}
export interface Operator {user:string;role:string;tenant:string}
export function savedOperator():Operator {try {const op=JSON.parse(localStorage.getItem('console.operator')??'null');if(op && ['user','role','tenant'].every(k=>typeof op[k]==='string'))return op;}catch{}return {user:'ops',role:'TENANT_ADMIN',tenant:'default'};}
export class ConsoleRequestError extends Error {constructor(public status:number,message:string){super(message);}}
export async function consoleRequest<T>(op:Operator,path:string,method='GET',body?:unknown,signal?:AbortSignal):Promise<T>{
 const response=await fetch('/console'+path,{method,signal,cache:'no-store',redirect:'error',headers:{'Content-Type':'application/json','X-Console-User':op.user,'X-Console-Role':op.role,'X-Console-Tenant':op.tenant},body:body===undefined?undefined:JSON.stringify(body)});
 if(!response.ok){
  let explanation='';
  if(response.status===422){try{const body=await response.json();if(typeof body.detail==='string'&&body.detail.startsWith('execution constraints invalid:'))explanation='执行约束配置未通过服务端校验：'+body.detail.slice(0,500);}catch{}}
  throw new ConsoleRequestError(response.status,explanation||`HTTP ${response.status}：${method==='GET'?'读取失败，请核对权限和服务状态':'变更未获成功确认，请先只读核对状态'}。`);
 }
 return await response.json() as T;
}
export function presentation(row:AgentVersion):Record<string,string>{const v=row.config.presentation;return v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.entries(v).filter(([,value])=>typeof value==='string')):{};}
