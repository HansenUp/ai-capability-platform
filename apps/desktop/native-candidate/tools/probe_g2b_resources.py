"""Owned synthetic resource probes only. No package/build execution."""
import errno,json,os,plistlib,signal,subprocess,sys,tempfile,time,shutil
from pathlib import Path
base=Path(__file__).resolve().parents[1];e=base/'g2-b-preflight';root=Path(tempfile.mkdtemp(prefix='f8-resource-volume-',dir='/private/tmp'));mount=root/'mount';mount.mkdir();image=root/'probe.dmg';mounted=False
report={'production_rss_limit_bytes':4*1024**3,'sample_interval_seconds':0.1,'disk_probe_capacity_bytes':256*1024**2,'scaled_probe':True}
try:
 c=subprocess.run(['/usr/bin/hdiutil','create','-size','256m','-type','UDIF','-fs','Case-sensitive APFS','-volname','F8ResourceProbe',str(image)],capture_output=True,text=True,timeout=60)
 report['create']={'exit':c.returncode,'stdout':c.stdout,'stderr':c.stderr}
 if c.returncode:raise RuntimeError('image create failed')
 mounted=True
 a=subprocess.run(['/usr/bin/hdiutil','attach','-plist','-nobrowse','-mountpoint',str(mount),str(image)],capture_output=True,timeout=60)
 if a.returncode:raise RuntimeError('attach failed: '+a.stderr.decode(errors='replace'))
 report['device']=next(x['dev-entry'] for x in plistlib.loads(a.stdout)['system-entities'] if x.get('mount-point')==str(mount))
 written=0;failure=None;start=time.monotonic()
 try:
  # Multiple files prove aggregate filesystem capacity, not RLIMIT_FSIZE.
  for i in range(512):
   if time.monotonic()-start>30:raise RuntimeError('disk fill timeout')
   with (mount/f'chunk-{i}').open('wb',buffering=0) as f:
    for j in range(8):written+=f.write(b'x'*(1024*1024))
 except OSError as ex:failure={'errno':ex.errno,'message':str(ex)}
 report['disk']={'written_bytes':written,'failure':failure,'image_logical_bytes':image.stat().st_size,'image_allocated_bytes':image.stat().st_blocks*512,'pass':bool(failure and failure['errno']==errno.ENOSPC)}
 if not report['disk']['pass']:raise RuntimeError('disk capacity probe did not fail with ENOSPC')
finally:
 if mounted:
  d=subprocess.run(['/usr/bin/hdiutil','detach',str(mount)],capture_output=True,text=True,timeout=60)
  report['detach']={'exit':d.returncode,'stdout':d.stdout,'stderr':d.stderr}
  if d.returncode==0:mounted=False
 if not mounted:shutil.rmtree(root)
 report['disk_cleanup_verified']=not root.exists()
 (e/'resource-volume-probe.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report),flush=True)
if mounted:raise SystemExit('detach failed; preserving owned image; no further work')
