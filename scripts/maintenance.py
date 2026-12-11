#!/usr/bin/env python3
"""Read-only source discovery and independent, bounded SQLite backups."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import admin_server as a
import manual_index as m

def now():
    return datetime.now(timezone.utc).isoformat()

def atomic_json(path,data):
    fd,name=tempfile.mkstemp(prefix=".scan-",dir=path.parent)
    try:
        with os.fdopen(fd,"w") as stream:
            json.dump(data,stream,ensure_ascii=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name,path)
    finally:
        Path(name).unlink(missing_ok=True)

def baseline(live,stage,work,fingerprint,approved):
    known={}
    # Live signatures only apply when the approval hash matches.
    if live.is_file():
        with closing(a.read_db(live)) as c:
            for rel,sha,size,mtime,dev,ino in c.execute("SELECT rel,sha,bytes,mtime,dev,ino FROM docs"):
                if approved.get(rel)==sha:
                    known[rel]=(size,mtime,dev,ino)
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='incremental_done'").fetchone():
                for rel,sha,size,mtime,dev,ino in c.execute("SELECT rel,sha,bytes,mtime,dev,ino FROM incremental_done"):
                    if rel not in approved:
                        approved[rel]=sha
                        known[rel]=(size,mtime,dev,ino)
    # The bulk checkpoint also covers duplicate paths.
    for path in (work,stage):
        if not path.is_file():
            continue
        try:
            with closing(a.read_db(path)) as c:
                meta=dict(c.execute("SELECT key,value FROM bulk_meta"))
                if meta.get("manifest_sha256")!=fingerprint:
                    continue
                for rel,size,mtime,dev,ino in c.execute("SELECT rel,bytes,mtime,dev,ino FROM bulk_done"):
                    known[rel]=(size,mtime,dev,ino)
        except (OSError,sqlite3.Error):
            # A changing checkpoint is not evidence that a file changed.
            continue
    return known

def scan(root,manifest,live,stage,work,output):
    raw=manifest.read_bytes()
    obj=json.loads(raw)
    if obj.get("schema")!=1 or not isinstance(obj.get("documents"),list):
        raise ValueError("Invalid manifest")
    approved={x["path"]:x["sha256"] for x in obj["documents"] if x.get("approved") is True}
    if not approved or any(not m.ID.fullmatch(v or "") for v in approved.values()):
        raise ValueError("Invalid approved manifest")
    known=baseline(live,stage,work,hashlib.sha256(raw).hexdigest(),approved)
    old={}
    if output.is_file():
        try:
            old={x["path"]:x for x in json.loads(output.read_text()).get("documents",[])}
        except (OSError,ValueError,KeyError,TypeError):
            pass
    seen=set();pending=[];unknown=0
    counts={"new":0,"changed":0,"missing":0,"invalid":0}
    for rel in m.candidates(root):
        seen.add(rel)
        sig=None
        try:
            file=m.safe_path(root,rel)
            sig=m.signature(file.stat())
            if rel in approved and rel not in known:
                unknown+=1
                continue
            if rel in approved and sig==known[rel]:
                continue
            kind="changed" if rel in approved else "new"
            cached=old.get(rel,{})
            sha=cached.get("sha256") if cached.get("signature")==list(sig) else None
            if not isinstance(sha,str) or not m.ID.fullmatch(sha):
                sha=m.digest(file)
            if m.signature(file.stat())!=sig:
                raise ValueError("File changed during scan")
            entry={"path":rel,"sha256":sha,"signature":list(sig),"approved":False,"status":kind}
        except (OSError,ValueError) as exc:
            kind="invalid"
            entry={"path":rel,"sha256":None,"signature":list(sig) if sig else None,"approved":False,"status":kind,"error":str(exc)[:2000]}
        counts[kind]+=1
        pending.append(entry)
    for rel in sorted(set(approved)-seen):
        counts["missing"]+=1
        pending.append({"path":rel,"sha256":approved[rel],"approved":False,"status":"missing"})
    result={"schema":1,"scanned_at":now(),"candidates":len(seen),"pending_baseline":unknown,"counts":counts,"documents":pending}
    atomic_json(output,result)
    return {k:v for k,v in result.items() if k!="documents"}

def backup(live,review,folder,leads=None,jobs=None):
    if folder.is_symlink():
        raise ValueError("Invalid scheduled backup folder")
    folder.mkdir(mode=0o700,exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime("%Y-%m-%d")
    dest=folder/stamp
    if dest.exists():
        return {"status":"already_exists","date":stamp}
    if not live.is_file():
        raise ValueError("Production database unavailable")
    sources=[live]+([review] if review.is_file() else [])+([leads] if leads is not None and leads.is_file() else [])+([jobs] if jobs is not None and jobs.is_file() and not jobs.is_symlink() else [])
    if shutil.disk_usage(folder).free<sum(p.stat().st_size for p in sources)*2+2*1024**3:
        raise ValueError("Insufficient free storage for backup")
    tmp=Path(tempfile.mkdtemp(prefix=".daily-",dir=folder))
    try:
        for src in sources:
            a.copy_snapshot(src,tmp/src.name)
        access_files=[live.with_name(name) for name in ("document-access.json","member-accounts.json") if live.with_name(name).is_file()]
        for src in access_files:
            shutil.copyfile(src,tmp/src.name)
            (tmp/src.name).chmod(0o600)
        atomic_json(tmp/"manifest.json",{"created_at":now(),"files":[p.name for p in sources+access_files]})
        os.rename(tmp,dest)
        fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)
    # Retain seven completed daily sets, never touch manual backups.
    sets=sorted(p for p in folder.iterdir() if re.fullmatch(r"\d{4}-\d{2}-\d{2}",p.name) and p.is_dir() and not p.is_symlink() and (p/"manifest.json").is_file())
    for p in sets[:-7]:
        names={x.name for x in p.iterdir()}
        if names<= {"manuals.sqlite","technical-reviews.sqlite","business-leads.sqlite","jobs.sqlite","document-access.json","member-accounts.json","manifest.json"} and {"manuals.sqlite","manifest.json"}<=names:
            for x in p.iterdir():
                x.unlink()
            p.rmdir()
    return {"status":"created","date":stamp,"files":[p.name for p in sources+access_files]}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["scan","backup"])
    args=parser.parse_args()
    os.umask(0o077)
    a.storage_guard()
    if args.action=="scan":
        root=m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
        if not root.is_relative_to(a.MOUNT.resolve()):
            raise ValueError("Manual root outside storage mount")
        result=scan(root,a.MANIFEST,a.LIVE,a.STAGE,a.WORK,a.DATA/"inventory/maintenance-scan.json")
    else:
        result=backup(a.LIVE,a.LIVE.with_name("technical-reviews.sqlite"),a.DATA/"backup/scheduled",a.LIVE.with_name("business-leads.sqlite"),a.DATA/"jobs/jobs.sqlite")
    m.emit(result)

if __name__=="__main__":
    main()
