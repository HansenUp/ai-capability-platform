import json,subprocess,sys
from pathlib import Path
b=Path(__file__).resolve().parents[1];p=json.loads((b/'g2-b-preflight/probe-exact-python.json').read_text())['profile'];rows=[]
for label,extra in [('minimal',''),('system_config','(allow file-read* (subpath "/private/etc") (subpath "/usr/share"))'),('dyld','(allow file-read* (subpath "/private/var/db/dyld") (subpath "/Library/Apple"))'),('devices','(allow file-read* (subpath "/dev"))')]:
 r=subprocess.run(['/usr/bin/sandbox-exec','-p',p+extra,sys.executable,'-I','-S','-c','print("READY",flush=True);import subprocess,socket,pathlib,resource,json;print("IMPORTS",flush=True)'],capture_output=True,text=True,timeout=10)
 rows.append({'label':label,'extra':extra,'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
(b/'g2-b-preflight/runtime-read-gaps.json').write_text(json.dumps(rows,indent=2));print(json.dumps(rows))
