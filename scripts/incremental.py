#!/usr/bin/env python3
"""Approved append-only incremental OCR; never publish without a second confirmation."""
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import uuid

import admin_server as a
import manual_index as m
from maintenance import atomic_json, now

LANG="eng+ind+chi_sim+chi_tra+jpn"
CONFIG="extract-v1:True:"+LANG
LEDGER="""CREATE TABLE IF NOT EXISTS incremental_done(
 rel TEXT PRIMARY KEY, sha TEXT NOT NULL, bytes INTEGER, mtime TEXT, dev TEXT,
 ino TEXT, status TEXT NOT NULL, batch TEXT NOT NULL
)"""
MAX_BATCH=20

def paths():
    d=a.LIVE.parent
    return d/"incremental-job.json",d/"incremental-stage.sqlite",d/".incremental.lock"

def state():
    job,_,_=paths()
    return json.loads(job.read_text()) if job.is_file() else {"status":"idle"}

def write(s):
    atomic_json(paths()[0],{**s,"updated_at":now()})

@contextmanager
def lock(path):
    with path.open("a+b") as f:
        try:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another indexing operation is active")
        yield

@contextmanager
def policy_lock():
    # Serialize saved-rule edits and live publication across processes.
    with a.LIVE.with_name(".document-policy.lock").open("a+b") as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        yield

def ready_base():
    if a.WORK.exists() or not a.STAGE.is_file() or not a.ready_report()[0]:
        raise ValueError("Full OCR must finish before incremental indexing")
    approved,fingerprint=a.manifest_info(a.MANIFEST)
    with closing(a.read_db(a.LIVE)) as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='bulk_meta'").fetchone():
            raise ValueError("Publish full OCR first")
        meta=dict(c.execute("SELECT key,value FROM bulk_meta"))
        done={r[0] for r in c.execute("SELECT rel FROM bulk_done")}
        if meta.get("manifest_sha256")!=fingerprint or done!={x["path"] for x in approved}:
            raise ValueError("Publish matching full OCR snapshot first")
    return approved

def list_candidates():
    scan=a.DATA/"inventory/maintenance-scan.json"
    if not scan.is_file():
        return []
    obj=json.loads(scan.read_text())
    return [x for x in obj.get("documents",[]) if x.get("status")=="new" and isinstance(x.get("sha256"),str) and m.ID.fullmatch(x["sha256"])]

def approve(payload):
    if not isinstance(payload,dict) or set(payload)!={"documents","confirmed"} or payload["confirmed"] is not True:
        raise ValueError("Explicit approval required")
    wanted=payload["documents"]
    if not isinstance(wanted,list) or not 1<=len(wanted)<=MAX_BATCH:
        raise ValueError("Select 1–20 PDFs")
    with lock(paths()[2]):
        if state()["status"] not in ("idle","published","failed","discarded"):
            raise ValueError("Finish or discard the current batch first")
        approved=ready_base()
        initial={x["path"] for x in approved}
        available={x["path"]:x for x in list_candidates()}
        root=m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
        seen=set();selected=[]
        with closing(a.read_db(a.LIVE)) as c:
            for row in wanted:
                if not isinstance(row,dict) or set(row)!={"path","sha256"} or not all(isinstance(v,str) for v in row.values()):
                    raise ValueError("Invalid selection")
                rel=row["path"];item=available.get(rel)
                if rel in seen or rel in initial or not item or item["sha256"]!=row["sha256"]:
                    raise ValueError("Candidate unavailable or already approved; refresh scan")
                if c.execute("SELECT 1 FROM docs WHERE rel=?",(rel,)).fetchone():
                    raise ValueError("Document already published")
                if c.execute("SELECT 1 FROM sqlite_master WHERE name='incremental_done'").fetchone() and c.execute("SELECT 1 FROM incremental_done WHERE rel=?",(rel,)).fetchone():
                    raise ValueError("Document already processed")
                file=m.safe_path(root,rel)
                if list(m.signature(file.stat()))!=item["signature"]:
                    raise ValueError("Candidate changed; rescan")
                parts=Path(rel).parts
                selected.append({"path":rel,"sha256":row["sha256"],"signature":item["signature"],
                    "brand":(parts[0] if len(parts)>1 else "Lainnya")[:100],
                    "model":(parts[1] if len(parts)>2 else "")[:160],"title":file.stem[:300]})
                seen.add(rel)
        paths()[1].unlink(missing_ok=True)
        job={"status":"queued","batch":uuid.uuid4().hex,"documents":selected,"completed":0,"created_at":now()}
        write(job)
        return job

def require_classification(stage,batch):
    # A deliberate empty-keyword policy remains supported; missing policy is not consent.
    import restricted_access as access
    path=a.LIVE.with_name("document-access.json")
    if not path.is_file():
        raise ValueError("Save document access policy before publication")
    policy=access.load(path,access.EMPTY)
    if access.protection_disabled(policy):
        return
    with closing(access.open_index(stage)) as c:
        rows=c.execute("SELECT d.id,d.sha,d.brand,d.model,d.title,d.pages,d.missing,d.config FROM docs d JOIN incremental_done j ON j.rel=d.rel WHERE j.batch=? AND j.status='indexed'",(batch,))
        if any(not access.is_checked(policy,row) for row in rows):
            raise ValueError("Classify the ready incremental batch before publication")

def request(action,payload):
    if not isinstance(payload,dict) or set(payload)!={"batch","confirmed"} or payload["confirmed"] is not True:
        raise ValueError("Explicit confirmation required")
    with lock(paths()[2]):
        s=state()
        if s.get("batch")!=payload["batch"]:
            raise ValueError("Batch changed; refresh")
        if action=="publish" and s["status"]=="ready":
            require_classification(paths()[1],s["batch"])
            s["status"]="publish_requested"
        elif action=="discard" and s["status"] in ("queued","ready","failed"):
            paths()[1].unlink(missing_ok=True);s["status"]="discarded"
        else:
            raise ValueError("Action not allowed in current state")
        write(s);return s

def assert_source(root,row,hash_check=True):
    file=m.safe_path(root,row["path"])
    if list(m.signature(file.stat()))!=row["signature"] or (hash_check and m.digest(file)!=row["sha256"]):
        raise ValueError("Approved source changed: "+row["path"])
    return file

def checked_source(s,root,row):
    try:
        return assert_source(root,row)
    except (FileNotFoundError,ValueError):
        s["failed_document"]=row["path"]
        raise

def document_pages(s,row,file):
    # Only document-specific extraction failures are eligible for automated
    # isolation. Infrastructure/SQLite failures remain batch-level failures.
    try:
        yield from m.extract(file,True,LANG)
    except (ValueError,subprocess.SubprocessError) as exc:
        s["failed_document"]=row["path"]
        stderr=getattr(exc,"stderr",None)
        if isinstance(stderr,bytes):
            stderr=stderr.decode("utf-8",errors="replace")
        s["error_detail"]=(str(exc)+("\n"+stderr if isinstance(stderr,str) else ""))[:2000]
        raise

def build(s,root):
    ready_base()
    _,stage,_=paths()
    if any(Path(str(a.LIVE)+x).exists() for x in ("-wal","-shm","-journal")):
        raise ValueError("Live SQLite sidecar exists")
    if shutil.disk_usage(stage.parent).free < 3*a.LIVE.stat().st_size+2*1024**3:
        raise ValueError("Insufficient free space for staging and backup")
    sig=list(m.signature(a.LIVE.stat()))
    stage.unlink(missing_ok=True)
    s.pop("failed_document",None)
    s.pop("error_detail",None)
    s.update(status="building",completed=0,base_signature=sig)
    write(s)
    a.copy_snapshot(a.LIVE,stage)
    if list(m.signature(a.LIVE.stat()))!=sig:
        raise ValueError("Production snapshot changed")
    added=duplicates=pages=missing=0
    with closing(sqlite3.connect(stage)) as c:
        c.execute("PRAGMA journal_mode=DELETE")
        c.execute("PRAGMA synchronous=FULL")
        c.execute(LEDGER)
        c.commit()
        for row in s["documents"]:
            file=checked_source(s,root,row)
            rel,sha=row["path"],row["sha256"]
            brand,model,title=row["brand"],row["model"],row["title"]
            with c:
                if c.execute("SELECT 1 FROM docs WHERE rel=?",(rel,)).fetchone() or c.execute("SELECT 1 FROM incremental_done WHERE rel=?",(rel,)).fetchone():
                    raise ValueError("Already indexed: "+rel)
                duplicate=c.execute("SELECT 1 FROM docs WHERE sha=? AND brand=? AND model=?",(sha,brand,model)).fetchone()
                if duplicate:
                    status="duplicate";duplicates+=1
                else:
                    status="indexed";doc_id=hashlib.sha256(rel.encode("utf-8")).hexdigest()
                    total=bad=0
                    for page,body,method in document_pages(s,row,file):
                        total+=1
                        bad+=int(method in ("missing","partial") or not body.strip())
                        c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(doc_id,page,body,m.codes(body),method))
                    if total<1:
                        s["failed_document"]=rel
                        raise ValueError("No pages extracted: "+rel)
                    c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(doc_id,rel,brand,model,title,*row["signature"],sha,total,bad,CONFIG))
                    added+=1;pages+=total;missing+=bad
                checked_source(s,root,row)
                c.execute("INSERT INTO incremental_done VALUES(?,?,?,?,?,?,?,?)",(rel,sha,*row["signature"],status,s["batch"]))
            s["completed"]+=1;write(s)
        if c.execute("PRAGMA quick_check").fetchone()[0]!="ok":
            raise ValueError("Staging integrity check failed")
    s.update(status="ready",added=added,duplicates=duplicates,pages=pages,missing=missing,stage_signature=list(m.signature(stage.stat())))
    write(s)

def publish(s,root):
    _,stage,_=paths()
    # Recover idempotently if a restart happened after atomic replacement.
    with closing(a.read_db(a.LIVE)) as c:
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='incremental_done'").fetchone():
            n=c.execute("SELECT count(*) FROM incremental_done WHERE batch=?",(s["batch"],)).fetchone()[0]
            if n==len(s["documents"]):
                s["status"]="published";write(s);return
    ready_base()
    if list(m.signature(a.LIVE.stat()))!=s["base_signature"] or list(m.signature(stage.stat()))!=s["stage_signature"]:
        raise ValueError("Snapshot changed; rebuild batch")
    for row in s["documents"]:
        checked_source(s,root,row)
    if any(Path(str(a.LIVE)+x).exists() for x in ("-wal","-shm","-journal")):
        raise ValueError("Live SQLite sidecar exists")
    with policy_lock():
        if s.get("policy_token"):
            import admin_workflow as workflow
            current=workflow.policy_settings(a.LIVE)
            if not current["can_publish"] or current["token"]!=s["policy_token"]:
                s["status"]="ready"
                write(s)
                return
        require_classification(stage,s["batch"])
        backup=a.backup_live()
        s["backup"]=backup;write(s)
        a.copy_snapshot(stage,a.LIVE)
        s["status"]="published";write(s)
        stage.unlink(missing_ok=True)

def run():
    os.umask(0o077)
    a.storage_guard()
    with lock(paths()[2]):
        s=state()
        if s["status"] not in ("queued","building","publish_requested"):
            return
        # This is the same lock as full indexing and full publication.
        with lock(a.LIVE.parent/".bulk-index.lock"):
            root=m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
            try:
                if s["status"]=="publish_requested":
                    publish(s,root)
                else:
                    build(s,root)
            except (OSError,ValueError,sqlite3.Error,subprocess.SubprocessError) as exc:
                s.update(status="failed",error=str(exc)[:300]);write(s)
                raise

if __name__=="__main__":
    run()
