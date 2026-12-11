"""Private failure review; source storage stays read-only."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import shutil
import stat
import tempfile

import auto_index as auto
import incremental as inc
import manual_index as m
from maintenance import atomic_json

PAGE_SIZE=30
MAX_PREVIEW=2*1024*1024
MAX_ORIGINAL=32*1024*1024

def identifier(rel,fp):
    return hashlib.sha256(json.dumps([rel,fp],ensure_ascii=True,separators=(",",":")).encode()).hexdigest()

def entries(saved):
    scan=inc.a.DATA/"inventory/maintenance-scan.json"
    rows=json.loads(scan.read_text()).get("documents",[]) if scan.is_file() else []
    current={r["path"]:r for r in rows}
    result=[]
    for table,status in (("rejected","held"),("retrying","retrying")):
        for rel,item in saved.get(table,{}).items():
            row=current.get(rel)
            if not row or row.get("status")!="new" or auto.fingerprint(row)!=item["fingerprint"]:
                continue
            result.append({**item,"path":rel,"status":status})
    for row in rows:
        if row.get("status")=="invalid":
            result.append({"path":row["path"],"status":"invalid","phase":"scan",
                           "fingerprint":[None,row.get("signature")],
                           "reason":row.get("error","Scanner rejected file; new scan required"),
                           "attempts":None})
    decisions=saved.get("decisions",{})
    for row in result:
        row["id"]=identifier(row["path"],row["fingerprint"])
        row["decision"]=decisions.get(row["id"])
    return sorted(result,key=lambda row:(row["status"]=="retrying",row["path"]))

def summary():
    saved=auto.read_state()
    result=entries(saved)
    return {"enabled":os.environ.get("MTK_AUTO_INDEX")=="1",
            "updated_at":saved.get("updated_at"),"error":saved.get("controller_error"),
            "held":sum(r["status"]=="held" for r in result),
            "retrying":sum(r["status"]=="retrying" for r in result),
            "invalid":sum(r["status"]=="invalid" for r in result),
            "max_attempts":auto.MAX_ATTEMPTS}

def find_entry(saved,ident):
    if not isinstance(ident,str) or not m.ID.fullmatch(ident):
        raise ValueError("Invalid report identifier")
    for row in entries(saved):
        if row["id"]==ident:
            return row
    raise ValueError("File changed or report no longer current; refresh")

def verify_source(row):
    root=m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
    file=m.safe_path(root,row["path"])
    sha,sig=row["fingerprint"]
    if sig is None or list(m.signature(file.stat()))!=sig:
        raise ValueError("Source changed or unverified; rescan before preview")
    if sha and m.digest(file)!=sha:
        raise ValueError("Source hash changed; rescan")
    return file

def original(payload):
    """Return unchanged bytes, only for a current reviewed source and explicit admin confirmation."""
    if not isinstance(payload,dict) or set(payload)!={"action","id","confirmed"} or payload.get("action")!="original" or payload["confirmed"] is not True:
        raise ValueError("Explicit original-file review confirmation required")
    row=find_entry(auto.read_state(),payload["id"])
    sha,sig=row["fingerprint"]
    if not sig or sig[0]>MAX_ORIGINAL:
        raise ValueError("Original download limited to 32 MiB; use authorized SSH access for larger files")
    file=verify_source(row)
    fd=os.open(file,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        before=os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or list(m.signature(before))!=sig:
            raise ValueError("Source changed; rescan required")
        body=stream.read(MAX_ORIGINAL+1)
        after=os.fstat(stream.fileno())
    if len(body)>MAX_ORIGINAL or len(body)!=before.st_size or list(m.signature(after))!=sig:
        raise ValueError("Source changed or exceeds download limit")
    if sha and hashlib.sha256(body).hexdigest()!=sha:
        raise ValueError("Source hash changed; rescan required")
    verify_source(row)
    return body

def preview(row,page):
    if type(page) is not int or not 1<=page<=5000:
        raise ValueError("Invalid page")
    file=verify_source(row)
    with tempfile.TemporaryDirectory(prefix="mtk-review-") as temp:
        output=Path(temp)/"page"
        png=output.with_suffix(".png")
        diagnostics=[]
        def render(source,label):
            png.unlink(missing_ok=True)
            run=subprocess.run(["pdftoppm","-f",str(page),"-l",str(page),"-scale-to","1200",
                                "-png","-singlefile",str(source),str(output)],
                               capture_output=True,timeout=25)
            if run.returncode or not png.is_file() or not 0<png.stat().st_size<=MAX_PREVIEW:
                diagnostics.append(label+" (exit "+str(run.returncode)+"): "+run.stderr.decode("utf-8",errors="replace")[:700])
                return None
            body=png.read_bytes()
            if not body.startswith(b"\x89PNG\r\n\x1a\n"):
                diagnostics.append(label+": Invalid preview")
                return None
            verify_source(row)
            return {"page":page,"image":base64.b64encode(body).decode("ascii")}
        try:
            result=render(file,"Poppler")
        except (OSError,subprocess.SubprocessError) as exc:
            diagnostics.append("Poppler: "+str(exc)[:700]);result=None
        if result:
            return result
        # Optional alternate renderer. Never change source, remove encryption,
        # publish a repair, or treat a successful preview as approval.
        # Do not retry permissions holds through an alternative renderer.
        if not row.get("reason","").startswith("HOLD:") and shutil.which("mutool") and file.stat().st_size<=MAX_ORIGINAL:
            try:
                png.unlink(missing_ok=True)
                run=subprocess.run(["mutool","draw","-F","png","-r","96","-w","1200","-h","1200","-o",str(png),str(file),str(page)],
                                   capture_output=True,timeout=25)
                if run.returncode==0 and png.is_file() and 0<png.stat().st_size<=MAX_PREVIEW:
                    body=png.read_bytes()
                    if body.startswith(b"\x89PNG\r\n\x1a\n"):
                        verify_source(row)
                        return {"page":page,"image":base64.b64encode(body).decode("ascii"),"renderer":"MuPDF (alternate preview; not proof of integrity)"}
                diagnostics.append("MuPDF (exit "+str(run.returncode)+"): "+run.stderr.decode("utf-8",errors="replace")[:700])
            except (OSError,subprocess.SubprocessError) as exc:
                diagnostics.append("MuPDF: "+str(exc)[:700])
        raise ValueError("Preview tidak dapat dibuka. "+ " | ".join(diagnostics)[:1600]+". Unduh file asli untuk peninjauan lokal; status indexing tetap.")
 
def handle(payload):
    if not isinstance(payload,dict):
        raise ValueError("Invalid request")
    action=payload.get("action")
    if action=="list":
        offset=payload.get("offset",0)
        if type(offset) is not int or not 0<=offset<=100000 or set(payload)-{"action","offset"}:
            raise ValueError("Invalid offset")
        rows=entries(auto.read_state())
        return {"total":len(rows),"rows":rows[offset:offset+PAGE_SIZE],"offset":offset}
    if action=="preview":
        if set(payload)!={"action","id","page"}:
            raise ValueError("Invalid preview request")
        return preview(find_entry(auto.read_state(),payload["id"]),payload["page"])
    if action not in ("keep","request_removal","retry") or set(payload)!={"action","id","confirmed"} or payload["confirmed"] is not True:
        raise ValueError("Explicit review confirmation required")
    if not auto.STATE_LOCK.acquire(blocking=False):
        raise ValueError("Automatic controller is busy; try again shortly")
    try:
        saved=auto.read_state()
        row=find_entry(saved,payload["id"])
        if row["status"]=="retrying":
            raise ValueError("Automatic retries still in progress")
        if action=="retry":
            if row["status"]!="held":
                raise ValueError("Scanner-invalid PDF must be repaired/replaced before OCR")
            if row.get("reason","").startswith("HOLD:"):
                raise ValueError("Extraction permission must be resolved first")
            verify_source(row)
            saved.setdefault("rejected",{}).pop(row["path"],None)
            saved.setdefault("retrying",{}).pop(row["path"],None)
            saved.setdefault("observed",{}).pop(row["path"],None)
            saved.setdefault("decisions",{}).pop(row["id"],None)
        else:
            saved.setdefault("decisions",{})[row["id"]]={"action":action,"at":auto.time.time()}
        atomic_json(auto.state_path(),saved)
        return {"ok":True,"action":action}
    finally:
        auto.STATE_LOCK.release()
