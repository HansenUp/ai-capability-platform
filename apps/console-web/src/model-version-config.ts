/** Mirrors Runtime ModelPin shape only; this never attests a gateway deployment. */
export interface ModelPin {schema_version?:1;alias:string;provider_model:string;provider_version:string;deployment_id:string;route_sha256:string}
export type ModelPins=Record<string,ModelPin>;
const mutable=/(?:^|[-_:/\.])(latest|stable|default|current|rolling|main|master|production)(?:$|[-_:/\.])/i;
const fields=['schema_version','alias','provider_model','provider_version','deployment_id','route_sha256'];
export function modelPinError(value:unknown):string {
 if(value===undefined||value===null)return '';
 if(typeof value!=='object'||Array.isArray(value))return 'model_versions须为别名到固定版本的对象；原文已保留。';
 const entries=Object.entries(value);if(entries.length>16)return '最多配置16个模型别名。';
 for(const [alias,raw] of entries){
  if(!raw||typeof raw!=='object'||Array.isArray(raw))return '每个模型别名须对应完整固定版本对象。';
  const pin=raw as Record<string,unknown>;
  if(Object.keys(pin).some(k=>!fields.includes(k)))return '固定版本含未知字段；请在JSON中显式核对，不会静默丢弃。';
  if(pin.schema_version!==undefined&&pin.schema_version!==1)return '固定版本schema_version只支持整数1。';
  for(const [key,max] of [['alias',64],['provider_model',256],['provider_version',128],['deployment_id',128]] as const){if(typeof pin[key]!=='string'||[...(pin[key] as string)].length<1||[...(pin[key] as string)].length>max)return '模型别名、厂商模型、版本及部署标识须为长度合法的字符串。';}
  if(pin.alias!==alias)return '模型对象键必须与alias完全一致。';
  if(mutable.test(pin.provider_model as string)||mutable.test(pin.provider_version as string))return 'latest/stable等可变标签不能作为不可变版本。';
  if(!/^[A-Za-z0-9_.:-]+$/.test(pin.deployment_id as string))return '部署标识只能含字母、数字及_.:-。';
  if(typeof pin.route_sha256!=='string'||!/^[a-f0-9]{64}$/.test(pin.route_sha256))return '路由摘要须为64位小写十六进制SHA256。';
 }
 return '';
}
export function parseModelPins(text:string):ModelPins|null|undefined {
 if(!text.trim())return undefined;
 let value:unknown;try{value=JSON.parse(text);}catch{throw new Error('固定版本JSON无效；原文保留，未替换有效配置。');}
 const error=modelPinError(value);if(error)throw new Error(error);return value as ModelPins|null;
}
export function mergeModelPins(config:Record<string,unknown>,value:ModelPins|null|undefined):Record<string,unknown>{const error=modelPinError(value);if(error)throw new Error(error);const out={...config};if(value===undefined)delete out.model_versions;else out.model_versions=value;return out;}
export function pinSignature(value:unknown):string{return value===undefined?'__absent__':JSON.stringify(value);}
