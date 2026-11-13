import {readFile,stat} from "node:fs/promises";
export function validateExperienceLinks(value,now=Date.now()){
 if(!value||typeof value!=="object"||Array.isArray(value)||Object.keys(value).sort().join()!=="expires_at,profiles")throw new Error("Invalid experience manifest");
 const end=Date.parse(value.expires_at);
 if(!Number.isFinite(end)||end<=now||end-now>1800000||!value.profiles||typeof value.profiles!=="object"||Array.isArray(value.profiles))throw new Error("Experience manifest expired");
 const output={};
 for(const [key,address] of Object.entries(value.profiles)){
  if(!["governance","analytics","scenarios"].includes(key)||typeof address!=="string")throw new Error("Unknown experience profile");
  const url=new URL(address);
  if(url.protocol!=="http:"||url.hostname!=="127.0.0.1"||!url.port||url.username||url.password||url.search||url.hash||url.pathname!=="/")throw new Error("Non-loopback experience profile");
  output[key]=url.origin;
 }
 return output;
}
export async function readExperienceLinks(file){
 if(!file)return {};
 try{const info=await stat(file);if(!info.isFile()||info.size>4096)return {};return validateExperienceLinks(JSON.parse(await readFile(file,"utf8")));}catch{return {};}
}
