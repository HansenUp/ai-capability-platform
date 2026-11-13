import subprocess,sys,json
from pathlib import Path
py=str(Path(sys.executable).resolve()); rows=[]
cases={
 'minimal_print':f'(version 1)(deny default)(allow process-exec (literal "{py}"))(allow file-read*)(allow sysctl-read)',
 'allow_python_framework_exec':f'(version 1)(deny default)(allow process-exec (subpath "/Library/Frameworks/Python.framework"))(allow file-read*)(allow sysctl-read)',
}
for name,profile in cases.items():
 r=subprocess.run(['/usr/bin/sandbox-exec','-p',profile,py,'-I','-S','-c','print("PROBE_READY")'],capture_output=True,text=True,timeout=10)
 rows.append({'name':name,'profile':profile,'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
Path(__file__).resolve().parents[1].joinpath('g2-b-preflight/runtime-gap.json').write_text(json.dumps(rows,indent=2));print(json.dumps(rows))
