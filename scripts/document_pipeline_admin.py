"""Admin API: ID-only recovery actions and bounded public HTTPS bulk requests."""
import bulk_download as bulk
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time

CONTROL=Path("/var/lib/multitek-document-pipeline")
ID=re.compile(r"[a-f0-9]{64}\Z")
LIMIT=32*1024*1024

def snapshot():
    p=CONTROL/"status.json"
    if not p.is_file():return {"available":False,"counts":{},"rows":[],"sources":[]}
    data=json.loads(p.read_text())
    if data.get("schema")!=1:raise ValueError("Invalid pipeline status")
    return {"available":True,**data}

def find(ident):
    if not isinstance(ident,str) or not ID.fullmatch(ident):raise ValueError("Invalid record ID")
    for row in snapshot()["rows"]:
        if row["id"]==ident:return row
    raise ValueError("Record unavailable; refresh")

def download(payload):
    if set(payload)!={"action","id","kind","confirmed"} or payload.get("action")!="download" or payload["confirmed"] is not True or payload["kind"] not in ("original","candidate"):
        raise ValueError("Explicit download confirmation required")
    row=find(payload["id"]);kind=payload["kind"]
    meta=row.get("exports",{}).get(kind)
    if not meta or meta["expires"]<=time.time():raise ValueError("Prepare export first; expires after one hour")
    path=CONTROL/"exports"/(row["id"]+"-"+kind+".pdf")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022 or not 0<s.st_size<=LIMIT:
            raise ValueError("Unsafe export")
        data=f.read(LIMIT+1)
    if len(data)!=s.st_size or hashlib.sha256(data).hexdigest()!=meta["sha"]:raise ValueError("Export changed")
    return data

def handle(payload):
    if not isinstance(payload,dict):raise ValueError("Invalid payload")
    action=payload.get("action")
    if action=="bulk_list":
        if set(payload)!={"action"}:raise ValueError("Invalid list request")
        data=snapshot()
        return {"available":"bulk_jobs" in data,"jobs":data.get("bulk_jobs",[]),"error":data.get("bulk_error",""),"engine":data.get("bulk_engine",5),"throttle":data.get("bulk_throttle",{})}
    if action=="bulk_report":
        if set(payload)!={"action","id","offset"} or not isinstance(payload["id"],str) or not bulk.JOB.fullmatch(payload["id"]) or type(payload["offset"])!=int or not 0<=payload["offset"]<=1500:
            raise ValueError("Invalid report request")
        ident=payload["id"]
        if not any(j["id"]==ident for j in snapshot().get("bulk_jobs",[])):raise ValueError("Job unavailable")
        path=CONTROL/"bulk-reports"/(ident+".json")
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022 or st.st_size>4*1024**2:raise ValueError("Unsafe bulk report")
            data=json.load(f)
        if data["id"]!=ident:raise ValueError("Report identity mismatch")
        rows=data.pop("events")
        offset=payload["offset"]
        # Paginated JSON only; no arbitrary file paths or executable exports.
        result={**data,"events":rows[offset:offset+50],"total":len(rows),"offset":offset}
        if offset:result.pop("pending_at_last_event",None)
        return result
    if isinstance(action,str) and action.startswith("bulk_"):
        req=bulk.request(payload)
        directory=CONTROL/"requests"
        if directory.is_symlink() or not directory.is_dir() or not snapshot().get("available"):raise ValueError("Pipeline not installed")
        if "bulk_jobs" not in snapshot():raise ValueError("Bulk worker not installed")
        if sum(1 for _ in directory.glob("bulk-*.json"))>=20:raise ValueError("Bulk request queue full; retry after worker processes requests")
        target=directory/("bulk-"+req["id"]+".json")
        fd,name=tempfile.mkstemp(prefix=".bulk-",dir=directory)
        try:
            with os.fdopen(fd,"w") as f:
                json.dump(req,f);f.flush();os.fsync(f.fileno())
            try:os.link(name,target)
            except FileExistsError:raise ValueError("Job request already queued")
        finally:Path(name).unlink(missing_ok=True)
        return {"queued":True,"id":req["id"]}
    if action=="list":
        offset=payload.get("offset",0)
        if set(payload)-{"action","offset"} or type(offset)!=int or not 0<=offset<=2000:raise ValueError("Invalid offset")
        result=snapshot()
        rows=result.pop("rows")
        return {**result,"rows":rows[offset:offset+30],"total":len(rows),"offset":offset}
    if set(payload)!={"action","id","confirmed"} or payload["confirmed"] is not True or action not in ("restore","retry","export_original","export_candidate","publish_candidate"):
        raise ValueError("Explicit confirmation required")
    row=find(payload["id"])
    if action=="restore" and (row["status"] not in ("QUARANTINED","QUARANTINE_PENDING") or not row.get("backup")):raise ValueError("Not restorable")
    if action=="retry" and row["status"] not in ("REVIEW","VALID","WAIT","RETRY","RESTORED"):raise ValueError("Retry not available")
    if action=="publish_candidate" and (row.get("origin")!="bulk" or row["status"]!="REVIEW" or not row.get("candidate_equivalent") or not row.get("candidate") or not row.get("backup")):raise ValueError("No approved-equivalence candidate available")
    if action=="export_original" and not row.get("backup"):raise ValueError("Original not archived")
    if action=="export_candidate" and not row.get("candidate"):raise ValueError("No repair candidate")
    directory=CONTROL/"requests"
    if directory.is_symlink() or not directory.is_dir():raise ValueError("Pipeline not installed")
    target=directory/(row["id"]+".json")
    fd,name=tempfile.mkstemp(prefix=".request-",dir=directory)
    try:
        with os.fdopen(fd,"w") as f:
            json.dump({"id":row["id"],"action":action},f);f.flush();os.fsync(f.fileno())
        try:os.link(name,target)
        except FileExistsError:raise ValueError("Request already queued")
    finally:Path(name).unlink(missing_ok=True)
    return {"queued":True,"action":action}
