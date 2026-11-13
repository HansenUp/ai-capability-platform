import subprocess,json,sys
from pathlib import Path
b=Path(__file__).resolve().parents[1];profile=json.loads((b/'g2-b-preflight/probe-exact-python.json').read_text())['profile'];rows=[]
for path in ['/System','/usr','/private/var','/Library']:
 p=profile+f'(allow file-read* (subpath "{path}"))'
 r=subprocess.run(['/usr/bin/sandbox-exec','-p',p,str(Path(sys.executable).resolve()),'-I','-S','-c','print("READY")'],capture_output=True,text=True,timeout=10)
 rows.append({'path':path,'exit':r.returncode,'out':r.stdout,'err':r.stderr})
(b/'g2-b-preflight/dyld-path-tests.json').write_text(json.dumps(rows,indent=2));print(json.dumps(rows))
