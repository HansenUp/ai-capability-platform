"""Approved G1 archive-only sequential fetch. Never extract, install or execute archives."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import uuid

ROOT=Path(__file__).resolve().parents[1]
CACHE=Path.home()/"Library/Caches/AIPlatform/f8-native-g1/000ff71a45fe"
DISK_CAP=256*1024*1024
TRANSFER_CAP=128*1024*1024
inventory_path=ROOT/"g0-evidence/download-inventory.json"
lock_path=ROOT/"src-tauri/Cargo.lock"
expected=json.loads((ROOT/"g0-evidence/summary.json").read_text())
assert hashlib.sha256(inventory_path.read_bytes()).hexdigest()==expected['inventory_sha256']
assert hashlib.sha256(lock_path.read_bytes()).hexdigest()==expected['lock_sha256']
items=json.loads(inventory_path.read_text())
sizes=json.loads((ROOT/"g1-size-evidence/sizes.json").read_text())
assert len(items)==392 and len(sizes)==392
size_map={(r['name'],r['version']):r for r in sizes}
for item in items:
    size=size_map[(item['name'],item['version'])]
    assert size['bytes'] is not None and size['expected_sha256']==item['sha256'] and size['url']==item['download_url']
    assert item['download_url']==f"https://static.crates.io/crates/{item['name']}/{item['name']}-{item['version']}.crate"
    assert '/' not in item['name'] and '/' not in item['version']
for parent in [CACHE,*CACHE.parents]:
    if parent.is_symlink():raise RuntimeError("symlink cache path rejected")
if CACHE.exists():raise RuntimeError("cache directory already exists; inspect ownership before any resume")
CACHE.mkdir(parents=True,mode=0o700)
started=datetime.datetime.now(datetime.timezone.utc)
report={"status":"RUNNING","started_utc":started.isoformat(),"retain_until_utc":(started+datetime.timedelta(days=14)).isoformat(),
 "deletion_requires_confirmation":True,"lock_sha256":expected['lock_sha256'],"inventory_sha256":expected['inventory_sha256'],
 "disk_cap_bytes":DISK_CAP,"application_receive_cap_bytes":TRANSFER_CAP,"application_received_bytes":0,"completed":[],"failure":None}

def usage():
    total=0
    for p in CACHE.iterdir():
        st=p.lstat()
        if not stat.S_ISREG(st.st_mode):raise RuntimeError("unexpected cache entry")
        total+=st.st_size
    return total

def save():
    data=json.dumps(report,indent=2).encode()
    target=CACHE/"manifest.json"
    prior=target.stat().st_size if target.exists() else 0
    if usage()-prior+len(data)>DISK_CAP:raise RuntimeError("metadata disk cap exceeded")
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as stream:stream.write(data)

part=None
process=None
try:
    save()
    for item in items:
        size=size_map[(item['name'],item['version'])]['bytes']
        if report['application_received_bytes']+size>TRANSFER_CAP:raise RuntimeError("transfer budget insufficient")
        if usage()+size+262144>DISK_CAP:raise RuntimeError("disk budget insufficient")
        name=f"{item['name']}-{item['version']}.crate"
        final=CACHE/name
        if final.exists():raise RuntimeError("unexpected existing archive")
        part=CACHE/(name+"."+uuid.uuid4().hex+".part")
        fd=os.open(part,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        own_inode=part.stat().st_ino
        digest=hashlib.sha256();received=0
        command=["/usr/bin/curl","-q","--fail","--silent","--show-error","--max-time","60","--max-filesize",str(size),"--proto","=https",item['download_url']]
        process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        with os.fdopen(fd,'wb') as output:
            while True:
                chunk=process.stdout.read(65536)
                if not chunk:break
                received+=len(chunk);report['application_received_bytes']+=len(chunk)
                if received>size or report['application_received_bytes']>TRANSFER_CAP:raise RuntimeError("received size/budget exceeded")
                output.write(chunk);digest.update(chunk)
            output.flush();os.fsync(output.fileno())
        error=process.stderr.read().decode(errors='replace')
        code=process.wait();process=None
        if code:raise RuntimeError(f"download failed for {name}: curl {code}: {error[:500]}")
        if received!=size or digest.hexdigest()!=item['sha256']:raise RuntimeError(f"length/checksum mismatch: {name}")
        # Exclusive hard-link publish cannot overwrite an existing archive.
        os.link(part,final,follow_symlinks=False);part.unlink();part=None
        report['completed'].append({"name":item['name'],"version":item['version'],"bytes":received,"sha256":digest.hexdigest(),"file":name})
        save()
        if len(report['completed'])%25==0:print(json.dumps({"verified":len(report['completed']),"received":report['application_received_bytes']}),flush=True)
    report['status']='COMPLETE'
except BaseException as exc:
    if process is not None:
        process.terminate();process.wait();process=None
    if part is not None and part.exists() and not part.is_symlink() and part.stat().st_ino==own_inode:
        part.unlink()
    report['status']='PAUSED_ERROR';report['failure']=str(exc)
finally:
    report['finished_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat()
    save()
    report['disk_bytes']=usage()
    save()
    (ROOT/'g1-size-evidence/download-result.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({"status":report['status'],"verified":len(report['completed']),"received_bytes":report['application_received_bytes'],"disk_bytes":usage(),"failure":report['failure'],"cache":str(CACHE)}),flush=True)
if report['status']!='COMPLETE':sys.exit(1)
