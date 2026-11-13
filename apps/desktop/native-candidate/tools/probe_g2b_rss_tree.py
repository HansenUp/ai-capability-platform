import json,os,signal,subprocess,sys,tempfile,time,shutil
from pathlib import Path
base=Path(__file__).resolve().parents[1];root=Path(tempfile.mkdtemp(prefix='f8-rss-tree-',dir='/private/tmp'));threshold=96*1024**2
# All descendants are self-authored. One grandchild deliberately changes session.
leaf="import time; time.sleep(.7); x=bytearray(64*1024**2); time.sleep(20)"
child="import subprocess,sys,time; subprocess.Popen([sys.executable,'-I','-S','-c',"+repr(leaf)+"],start_new_session=True); time.sleep(20)"
parent="import subprocess,sys,time; subprocess.Popen([sys.executable,'-I','-S','-c',"+repr(child)+"]); subprocess.Popen([sys.executable,'-I','-S','-c',"+repr(leaf)+"]);time.sleep(20)"
p=subprocess.Popen([sys.executable,'-I','-S','-c',parent],start_new_session=True)
def snapshot():
 r=subprocess.run(['/bin/ps','-axo','pid=,ppid=,rss=,lstart='],capture_output=True,text=True,check=True,timeout=5)
 rows={}
 for line in r.stdout.splitlines():
  v=line.split(None,3)
  if len(v)==4:rows[int(v[0])]={'ppid':int(v[1]),'rss':int(v[2])*1024,'birth':v[3]}
 return rows
owned={};peak=0;trigger=False;report={};start=time.monotonic()
try:
 while time.monotonic()-start<10:
  rows=snapshot(); current={p.pid}; changed=True
  while changed:
   added={pid for pid,v in rows.items() if v['ppid'] in current};changed=not added.issubset(current);current|=added
  for pid in current:
   if pid in rows:owned.setdefault(pid,rows[pid]['birth'])
  valid={pid:v for pid,v in rows.items() if pid in owned and v['birth']==owned[pid]}
  rss=sum(v['rss'] for v in valid.values());peak=max(peak,rss)
  if len(owned)>=4 and rss>threshold:trigger=True;break
  time.sleep(.1)
 report={'production_threshold_bytes':4*1024**3,'probe_threshold_bytes':threshold,'observed_peak_rss_bytes':peak,'tracked_processes':len(owned),'exceeded':trigger,'detached_grandchild_included':len(owned)>=4,'elapsed_to_trigger':round(time.monotonic()-start,3)}
finally:
 rows=snapshot()
 # Signal only recorded matching identities, descendants first; never global kill.
 for pid,birth in sorted(owned.items(),key=lambda x:x[0]==p.pid):
  if pid in rows and rows[pid]['birth']==birth:
   try:os.kill(pid,signal.SIGTERM)
   except ProcessLookupError:pass
 try:p.wait(timeout=5)
 except subprocess.TimeoutExpired:p.kill();p.wait()
 time.sleep(.2);rows=snapshot();remaining=[pid for pid,birth in owned.items() if pid in rows and rows[pid]['birth']==birth]
 report['remaining_matching_pids']=remaining;report['pass']=trigger and not remaining
 shutil.rmtree(root);report['temporary_cleanup']=not root.exists()
 (base/'g2-b-preflight/rss-tree-probe.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
