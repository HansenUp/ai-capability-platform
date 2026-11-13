"""Fail-closed version/archive-list probes; never builds or runs package code."""
import hashlib,json,os,subprocess,tempfile,shutil,time
from pathlib import Path
base=Path(__file__).resolve().parents[1];e=base/'g2-b-preflight';manifest=json.loads((e/'frozen-build-review-manifest.json').read_text());root=Path(tempfile.mkdtemp(prefix='f8-g2b-preflight-',dir='/private/tmp'));report={'stage':'toolchain_preflight','build_invocations':0,'checks':[]};start=time.monotonic()
def sha(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1024**2),b''):h.update(b)
 return h.hexdigest()
try:
 for t in manifest['tools']:
  if str(Path(t['path']).resolve())!=t['resolved'] or sha(t['resolved'])!=t['sha256']:raise ValueError('tool hash mismatch: '+t['path'])
 if sha(base/'src-tauri/Cargo.lock')!=manifest['lock_sha256']:raise ValueError('lock hash mismatch')
 ssl=Path('/private/etc/ssl/openssl.cnf');st=ssl.stat()
 if ssl.is_symlink() or st.st_uid!=0 or st.st_mode & 0o022 or st.st_size!=745 or sha(ssl)!='025f5e31cd7b2248a0a661d8d346452c31d98e280f3420c3f6017c74c829ae73':raise ValueError('SSL config changed')
 report['ssl_hash_before']=sha(ssl)
 report['frozen_hashes']='PASS'
 tool=Path(manifest['tools'][0]['path']).parent;clt=Path('/Library/Developer/CommandLineTools');sdk=clt/'SDKs/MacOSX.sdk'
 (root/'home').mkdir();(root/'tmp').mkdir();(root/'empty.a').write_bytes(b'!<arch>\n')
 execs=[t['resolved'] for t in manifest['tools'] if Path(t['path']).name!='sandbox-exec']
 profile='(version 1)(deny default)(allow process-fork)(allow signal (target self))(allow sysctl-read)(allow file-read-metadata)\n'
 profile+='(allow process-exec '+' '.join('(literal '+json.dumps(p)+')' for p in execs)+')\n'
 profile+='(allow file-read* (literal "/") (subpath "/System/Library") (subpath "/usr/lib") (subpath '+json.dumps(str(tool.parent))+') (subpath '+json.dumps(str(clt))+') (subpath '+json.dumps(str(root))+') (literal "/dev/null") (literal "/dev/urandom") (literal "/dev/random"))\n'
 profile+='(allow file-write* (subpath '+json.dumps(str(root))+') (literal "/dev/null"))'
 profile+='(allow file-read-data (literal "/private/etc/ssl/openssl.cnf"))'
 report['profile']=profile
 env={'HOME':str(root/'home'),'TMPDIR':str(root/'tmp'),'PATH':str(tool)+':'+str(clt/'usr/bin'),'SDKROOT':str(sdk),'CARGO_NET_OFFLINE':'true','CARGO_HOME':str(root/'home'),'LANG':'C'}
 commands=[[str(tool/'cargo'),'--version'],[str(tool/'rustc'),'-vV'],[str(clt/'usr/bin/clang'),'--version'],[str(clt/'usr/bin/ar'),'-t',str(root/'empty.a')],[str(clt/'usr/bin/ld'),'-version_details']]
 for cmd in commands:
  result=subprocess.run(['/usr/bin/sandbox-exec','-p',profile,*cmd],env=env,cwd=root,capture_output=True,text=True,timeout=20)
  report['checks'].append({'command':cmd,'exit':result.returncode,'stdout':result.stdout,'stderr':result.stderr})
  if result.returncode:raise RuntimeError('tool preflight failed; no build: '+cmd[0])
 report['status']='TOOLCHAIN_VERSION_PREFLIGHT_PASS'
except Exception as ex:report['status']='PAUSED_PRECONDITION_FAILURE';report['error']=str(ex)
finally:
 report['ssl_hash_after']=sha('/private/etc/ssl/openssl.cnf')
 if report.get('ssl_hash_before')!=report['ssl_hash_after']:report['status']='PAUSED_SSL_CHANGE'
 shutil.rmtree(root);report['cleanup_verified']=not root.exists();report['elapsed_seconds']=round(time.monotonic()-start,3)
 (e/'g2b-ssl-toolchain-preflight.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
raise SystemExit(0 if report['status']=='TOOLCHAIN_VERSION_PREFLIGHT_PASS' else 1)
