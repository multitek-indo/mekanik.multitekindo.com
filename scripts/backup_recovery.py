"""Bounded private index backups; never accept arbitrary paths from HTTP."""
from contextlib import closing
from pathlib import Path
import re
import json
import sqlite3

import manual_index as m
import bulk_index as bulk

KEEP=5
RESERVE=2*1024**3
NAME=re.compile(r"manuals-\d{8}-\d{6}-\d{6}\.sqlite")
DAY=re.compile(r"\d{4}-\d{2}-\d{2}")

def manual_files(folder):
    return sorted((p for p in folder.iterdir() if NAME.fullmatch(p.name) and not p.is_symlink() and p.is_file()),key=lambda p:p.name,reverse=True)

def prune(folder,preserve=()):
    """Only after a verified new snapshot. Keep selected restore source until done."""
    paths=manual_files(folder)
    protected=set(preserve)
    keep={p.name for p in paths if p.name in protected}
    for p in paths:
        if len(keep)>=KEEP:break
        keep.add(p.name)
    for p in paths:
        if p.name not in keep:
            try:
                p.unlink()
            except OSError as e:
                print("Backup retention could not remove",p.name,type(e).__name__,flush=True)

def select(folder,name):
    if not isinstance(name,str):
        raise ValueError("Pilih cadangan yang tersedia.")
    if NAME.fullmatch(name):
        p=folder/name
    elif name.startswith("daily:") and DAY.fullmatch(name[6:]):
        daily=folder/"scheduled"
        group=daily/name[6:]
        if daily.is_symlink() or group.is_symlink() or not (group/"manifest.json").is_file() or (group/"manifest.json").is_symlink():
            raise ValueError("Cadangan harian tidak tersedia.")
        p=group/"manuals.sqlite"
    else:
        raise ValueError("Nama cadangan tidak valid.")
    if p.is_symlink() or not p.is_file() or not p.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Cadangan tidak tersedia.")
    if any(Path(str(p)+s).exists() for s in ("-wal","-shm","-journal")):
        raise ValueError("Cadangan masih digunakan atau tidak lengkap.")
    return p

def listing(folder):
    manual=manual_files(folder)
    daily=[]
    base=folder/"scheduled"
    if base.is_dir() and not base.is_symlink():
        for p in sorted(base.iterdir(),key=lambda p:p.name,reverse=True):
            if not DAY.fullmatch(p.name):
                continue
            try:
                f=select(folder,"daily:"+p.name)
                daily.append({"name":"daily:"+p.name,"bytes":f.stat().st_size,"kind":"daily"})
            except (OSError,ValueError):
                continue
    return {"manual_count":len(manual),"manual_bytes":sum(p.stat().st_size for p in manual),
            "manual_limit":KEEP,"daily_count":len(daily),"daily_limit":7,
            "items":[{"name":p.name,"bytes":p.stat().st_size,"kind":"manual"} for p in manual[:KEEP+5]]+daily[:7]}

def saved_keywords(folder,name):
    """Return a historical keyword draft, never apply historical access decisions."""
    import restricted_access as access
    if not isinstance(name,str) or not name.startswith("daily:"):
        raise ValueError("Pilih cadangan harian.")
    db=select(folder,name)
    p=db.parent/"document-access.json"
    if p.is_symlink() or not p.is_file() or p.stat().st_size>16*1024*1024:
        raise ValueError("Aturan kata kunci tidak tersedia pada cadangan ini.")
    with p.open("rb") as f:
        raw=f.read(16*1024*1024+1)
    if len(raw)>16*1024*1024:
        raise ValueError("Cadangan aturan terlalu besar.")
    policy=json.loads(raw)
    if not isinstance(policy,dict) or policy.get("schema")!=1:
        raise ValueError("Format aturan tidak kompatibel.")
    return {"keywords":access.keywords(policy["keywords"]),
            "enabled":not access.protection_disabled(policy)}

def validate(path,root,approved,fingerprint):
    """Reject pre-full-index/incompatible backups and changed/missing source files."""
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
        if c.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
            raise ValueError("Cadangan rusak.")
        tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"docs","page_fts","bulk_meta","bulk_done"}<=tables:
            raise ValueError("Cadangan terlalu lama atau format tidak kompatibel.")
        meta=dict(c.execute("SELECT key,value FROM bulk_meta"))
        if meta.get("format")!="bulk-v1" or meta.get("manifest_sha256")!=fingerprint or meta.get("root")!=str(root):
            raise ValueError("Cadangan tidak cocok dengan koleksi awal.")
        done=bulk.checked_done(c,root)
        initial={x["path"]:x["sha256"] for x in approved}
        if set(done)!=set(initial):
            raise ValueError("Daftar dokumen awal tidak cocok.")
        if any(status not in ("indexed","reused","duplicate") for status in done.values()):
            raise ValueError("Catatan koleksi awal tidak lengkap.")
        expected={rel for rel,status in done.items() if status!="duplicate"}
        allowed=dict(initial)
        if "incremental_done" in tables:
            for rel,sha,size,mtime,dev,ino,status in c.execute("SELECT rel,sha,bytes,mtime,dev,ino,status FROM incremental_done"):
                if status not in ("indexed","duplicate") or rel in allowed or not isinstance(sha,str) or not m.ID.fullmatch(sha) or m.signature(m.safe_path(root,rel).stat())!=(size,mtime,dev,ino):
                    raise ValueError("Dokumen tambahan berubah atau tidak tersedia: "+rel)
                allowed[rel]=sha
                if status=="indexed":expected.add(rel)
        actual=set()
        for rel,sha,size,mtime,dev,ino in c.execute("SELECT rel,sha,bytes,mtime,dev,ino FROM docs"):
            if allowed.get(rel)!=sha or m.signature(m.safe_path(root,rel).stat())!=(size,mtime,dev,ino):
                raise ValueError("Sumber dokumen berubah atau tidak tersedia: "+rel)
            actual.add(rel)
        if actual!=expected:
            raise ValueError("Daftar dokumen tidak sesuai catatan pemeriksaan.")
        docs,pages,missing=c.execute("SELECT count(*),coalesce(sum(pages),0),coalesce(sum(missing),0) FROM docs").fetchone()
        if not docs or pages<docs or missing<0 or missing>pages:
            raise ValueError("Jumlah dokumen cadangan tidak valid.")
        if c.execute("SELECT count(*) FROM page_fts").fetchone()[0]!=pages:
            raise ValueError("Data halaman cadangan tidak lengkap.")
        return {"documents":docs,"pages":pages,"missing":missing}
