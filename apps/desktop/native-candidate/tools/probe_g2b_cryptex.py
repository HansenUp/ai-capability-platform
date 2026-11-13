import hashlib,json,os,subprocess,tempfile,shutil,sys,resource
from pathlib import Path
base=Path(__file__).resolve().parents[1];e=base/'g2-b-preflight';e.mkdir(exist_ok=True)
root=Path(tempfile.mkdtemp(prefix='f8-g2b-probe-',dir='/private/tmp'));allowed=root/'allowed';allowed.mkdir();secret=root/'secret';secret.write_text('synthetic')
python=str(Path(sys.executable).resolve())
profile=f'''(version 1)
(deny default)
(allow process-fork)
(allow process-exec (literal "{python}") (literal "/usr/bin/true") (literal "/Library/Frameworks/Python.framework/Versions/3.12/Resources/Python.app/Contents/MacOS/Python"))
(allow signal (target self))
(allow sysctl-read)

(allow file-read-metadata)
(allow file-read* (literal "/usr/bin/true") (subpath "/System/Library") (subpath "/System/Volumes/Preboot/Cryptexes/OS") (subpath "/usr/lib") (subpath "/Library/Frameworks/Python.framework") (subpath "{allowed}") (literal "/dev/null") (literal "/dev/urandom") (literal "/dev/random"))
(allow file-write* (subpath "{allowed}") (literal "/dev/null"))
'''
code="""import os,json,socket,subprocess,pathlib,resource,errno
r={}
ops={
 'allowed_write':lambda:pathlib.Path(ALLOWED+'/ok').write_text('ok'),
 'allowed_read':lambda:pathlib.Path(ALLOWED+'/ok').read_text(),
 'denied_read':lambda:pathlib.Path(SECRET).read_text(),
 'denied_write':lambda:pathlib.Path(SECRET).write_text('bad'),
 'network':lambda:socket.socket().connect(('127.0.0.1',9)),
 'allowed_exec':lambda:subprocess.run(['/usr/bin/true'],check=True),
 'denied_exec':lambda:subprocess.run(['/bin/echo','x'],check=True),
}
for k,fn in ops.items():
 try:fn();r[k]={'allowed':True}
 except OSError as ex:r[k]={'allowed':False,'errno':ex.errno,'error':str(ex)}
resource.setrlimit(resource.RLIMIT_FSIZE,(4096,4096))
try:
 with open(ALLOWED+'/large','wb') as f:f.write(b'x'*8192)
 r['fsize']={'blocked':False}
except OSError as ex:r['fsize']={'blocked':True,'errno':ex.errno,'size':os.stat(ALLOWED+'/large').st_size}
print(json.dumps(r))
"""
code='ALLOWED='+repr(str(allowed))+'\nSECRET='+repr(str(secret))+'\n'+code
report={'profile':profile,'python':python}
try:
 r=subprocess.run(['/usr/bin/sandbox-exec','-p',profile,python,'-I','-S','-c',code],capture_output=True,text=True,timeout=20)
 report.update(exit_code=r.returncode,stdout=r.stdout,stderr=r.stderr)
finally:
 shutil.rmtree(root);report['cleanup_verified']=not root.exists();(e/'probe-cryptex.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
