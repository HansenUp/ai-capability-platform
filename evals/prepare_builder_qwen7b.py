"""Prepare one approved public GGUF candidate; no inference, remote code or dependencies."""
from pathlib import Path
import hashlib,json,shutil,subprocess
ROOT=Path(__file__).resolve().parents[1]
REV='bb5d59e06d9551d752d08b292a50eb208b07ab1f'
FILES={
'qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf':(3993201344,'dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db'),
'qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf':(689872288,'539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a')}
def digest(path):
 with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def main():
 destination=ROOT/'.local/builder-models/qwen2.5-7b';destination.mkdir(parents=True,exist_ok=True)
 for name,(size,sha) in FILES.items():
  target=destination/name
  if target.exists():
   if target.stat().st_size==size and digest(target)==sha:print('VERIFIED_EXISTING',name,flush=True);continue
   raise RuntimeError('existing candidate invalid; refusing overwrite')
  partial=destination/(name+'.part')
  command=['/usr/bin/curl','--fail','--location','--show-error','--retry','0','--connect-timeout','20','--max-time','7200','--continue-at','-','--output',str(partial),f'https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/{REV}/{name}?download=true']
  subprocess.run(command,check=True)
  if partial.stat().st_size!=size or digest(partial)!=sha:raise RuntimeError('download size/hash mismatch')
  partial.rename(target);target.chmod(0o400);print('VERIFIED_DOWNLOAD',name,size,sha,flush=True)
 license_path=destination/'LICENSE'
 subprocess.run(['/usr/bin/curl','--fail','--silent','--show-error','--location','--max-time','30','--output',str(license_path),f'https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/{REV}/LICENSE'],check=True)
 data=license_path.read_bytes();assert len(data)==11343 and hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()=='6634c8cc3133b3848ec74b9f275acaaa1ea618ab'
 old=json.loads((ROOT/'docs/models/rag-generative-model.json').read_text());engine=destination/'engine'
 if not engine.exists():shutil.copytree(ROOT/'.local/rag-models/generator/engine',engine)
 for name,row in old['files'].items():
  if name.startswith('engine/'):
   p=destination/name;assert p.stat().st_size==row['size'] and digest(p)==row['sha256']
 print('CANDIDATE_READY',destination,flush=True)
if __name__=='__main__':main()
