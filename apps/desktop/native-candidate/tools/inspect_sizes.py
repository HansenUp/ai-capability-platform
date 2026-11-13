"""Read HEAD metadata only for the exact locked official archive URLs."""
import concurrent.futures
import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT=Path(__file__).resolve().parents[1]
source=ROOT/"g0-evidence/download-inventory.json"
items=json.loads(source.read_text())
OUT=ROOT/"g1-size-evidence"
OUT.mkdir(exist_ok=True)

def inspect(item):
    url=f"https://static.crates.io/crates/{item['name']}/{item['name']}-{item['version']}.crate"
    if item['download_url']!=url or not re.fullmatch(r"https://static\.crates\.io/crates/[a-zA-Z0-9_-]+/[a-zA-Z0-9_.+-]+\.crate",url):
        raise ValueError("locked URL mismatch")
    # -I sends HEAD. No redirect following, retry, GET, range or body fallback.
    result=subprocess.run(["/usr/bin/curl","-q","--head","--fail","--silent","--show-error","--max-time","20","--proto","=https",url],capture_output=True,text=True,timeout=25)
    row={"name":item['name'],"version":item['version'],"url":url,"method":"HEAD","expected_sha256":item['sha256'],"curl_exit":result.returncode,"bytes":None}
    headers=result.stdout
    statuses=re.findall(r"^HTTP/[^ ]+ (\d{3})",headers,re.M)
    row['http_status']=int(statuses[-1]) if statuses else None
    lengths=re.findall(r"^content-length:\s*(\d+)\s*$",headers,re.I|re.M)
    encoding=re.findall(r"^content-encoding:\s*(.+)$",headers,re.I|re.M)
    if result.returncode==0 and row['http_status']==200 and len(lengths)==1 and not encoding:
        row['bytes']=int(lengths[0])
    else:
        row['error']=result.stderr.strip() or "missing/ambiguous Content-Length or encoding"
    row['header_sha256']=hashlib.sha256(headers.encode()).hexdigest()
    return row

with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    rows=list(pool.map(inspect,items))
summary={"timestamp_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"inventory_sha256":hashlib.sha256(source.read_bytes()).hexdigest(),"count":len(rows),"known":sum(r['bytes'] is not None for r in rows),"unknown":sum(r['bytes'] is None for r in rows),"known_bytes":sum(r['bytes'] or 0 for r in rows),"body_requests":0,"method":"HEAD only"}
(OUT/"sizes.json").write_text(json.dumps(rows,indent=2))
(OUT/"summary.json").write_text(json.dumps(summary,indent=2))
print(json.dumps(summary))
