#!/usr/bin/python3
"""Root-only transactional repair for unindexed, structurally incomplete PDFs.

Install an independently verified pinned copy. No application imports, no
network, no PDF parser as root, no database or policy writes. One file per
transaction, durable original backup and journal. Never run from a mutable
service checkout. Operators must exclude non-cooperating source-tree writers.
"""
import argparse
from contextlib import ExitStack, contextmanager, closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
import shutil
from datetime import datetime, timezone

MOUNT=Path("/home/office.multititekindo.com")
ROOT=MOUNT/"port3/MANUAL BOOK"
DATA=MOUNT/"mechanic-hub-data"
SOURCES={"JACK":(MOUNT/"httrack-recovery/JACK-api/files","JACK"),
         "JUKI":(MOUNT/"httrack-recovery/JUKI-httrack","JUKI/Manual-Juki")}
BLOCKED={"software","private","restricted","firmware","eeprom",".git"}
MAX=512*1024*1024
VAULT=Path("/var/backups/multitek-mechanic-pdf-replacement")
MAX_VAULT=2*1024**3
MAX_TRANSACTIONS=20
RESERVE=512*1024**2
TXID=re.compile(r"[a-f0-9]{32}")
SHA=re.compile(r"[a-f0-9]{64}")

def require(ok,message):
    if not ok:raise ValueError(message)

def parts(rel):
    require(isinstance(rel,str) and "\\" not in rel and not rel.startswith("/"),"Invalid relative path")
    p=rel.split("/")
    require(all(x and x not in (".","..") and not x.startswith(".") and x.casefold() not in BLOCKED and not any(ord(c)<32 for c in x) for x in p),"Unsafe relative path")
    require(p[-1].lower().endswith(".pdf"),"Not a PDF")
    return p

@contextmanager
def open_dir(path):
    # Walk from / with no symlink traversal, including mount ancestors.
    require(path.is_absolute(),"Absolute directory required")
    with ExitStack() as stack:
        fd=os.open("/",os.O_RDONLY|os.O_DIRECTORY)
        stack.callback(os.close,fd)
        for part in path.parts[1:]:
            fd=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            stack.callback(os.close,fd)
        yield fd

@contextmanager
def parent_fd(base,rel):
    p=parts(rel)
    with open_dir(base.joinpath(*p[:-1])) as fd:
        yield fd,p[-1]

@contextmanager
def read_file(fd,name):
    handle=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
    with os.fdopen(handle,"rb") as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode),"Regular file required")
        yield stream

def read_small(directory,name,max_bytes):
    require(name==Path(name).name and not name.startswith("."),"Invalid filename")
    with open_dir(directory) as fd,read_file(fd,name) as f:
        raw=f.read(max_bytes+1)
        require(len(raw)<=max_bytes,"Input too large")
        return raw

def sig(s):
    return [s.st_size,str(s.st_mtime_ns),str(s.st_dev),str(s.st_ino)]

def fingerprint(f):
    s=os.fstat(f.fileno())
    require(0<=s.st_size<=MAX,"File too large")
    f.seek(0);header=f.read(5)
    f.seek(max(0,s.st_size-65536));eof=b"%%EOF" in f.read(65536)
    f.seek(0);h=hashlib.sha256();total=0
    for b in iter(lambda:f.read(1024*1024),b""):
        total+=len(b);require(total<=s.st_size,"File grew during read");h.update(b)
    require(total==s.st_size and sig(os.fstat(f.fileno()))==sig(s),"File changed")
    return {"sha":h.hexdigest(),"signature":sig(s),"header":header==b"%PDF-","eof":eof}

def checked_sig(f,expected):
    actual=fingerprint(f)
    require(actual["sha"]==expected["sha256"] and actual["signature"]==expected["signature"],"Audit is stale; recheck the PDFs")
    return actual

@contextmanager
def lock(name):
    with open_dir(DATA/"database") as fd:
        handle=os.open(name,os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        try:
            require(stat.S_ISREG(os.fstat(handle).st_mode),"Invalid lock file")
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            yield
        finally:os.close(handle)

def assert_idle():
    folder=DATA/"database"
    with open_dir(folder):
        require(not any((folder/name).exists() or (folder/name).is_symlink() for name in
            ("full-ocr-stage.sqlite.work.sqlite","incremental-stage.sqlite")),"Unfinished index stage")
        job=folder/"incremental-job.json"
        if job.exists() or job.is_symlink():
            s=json.loads(read_small(folder,job.name,4*1024*1024))
            require(s.get("status") in ("idle","published","discarded"),"Finish current OCR/publication first")

def check_index(rel,new_sha=None):
    """Guard every known baseline, not just docs. Never modify SQLite."""
    manifest=json.loads(read_small(DATA/"inventory","full-approved.json",64*1024*1024))
    require(manifest.get("schema")==1 and isinstance(manifest.get("documents"),list),"Invalid initial manifest")
    require(rel not in {x["path"] for x in manifest["documents"]},"Path is reserved in initial manifest")
    p=parts(rel)
    with open_dir(DATA/"database") as fd:
        for name in ("manuals.sqlite","full-ocr-stage.sqlite"):
            db=DATA/"database"/name
            with read_file(fd,name) as stream:
                before=sig(os.fstat(stream.fileno()))
                require(not any(Path(str(db)+s).exists() or Path(str(db)+s).is_symlink() for s in ("-wal","-shm","-journal")),"Active SQLite sidecar")
                with closing(sqlite3.connect(db.as_uri()+"?mode=ro&immutable=1",uri=True,timeout=3)) as c:
                    c.execute("PRAGMA trusted_schema=OFF")
                    tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    require({"docs","bulk_done","bulk_meta"}<=tables,"Missing baseline tables")
                    require(c.execute("SELECT 1 FROM docs WHERE rel=?",(rel,)).fetchone() is None,"PDF already indexed")
                    for table in ("bulk_done","incremental_done"):
                        if table in tables:
                            require(c.execute("SELECT 1 FROM "+table+" WHERE rel=?",(rel,)).fetchone() is None,"Path already processed")
                    if new_sha:
                        require(c.execute("SELECT 1 FROM docs WHERE sha=? AND brand=? AND model=?",
                            (new_sha,p[0][:100],p[1][:160])).fetchone() is None,"Recovery is a same-model duplicate")
                require(sig(db.stat())==before,"Index changed")

def safe_private(path,create=False):
    # Reject a writable ancestor, symlink or non-root ownership.
    for p in reversed(path.parents):
        s=p.lstat();require(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022,"Unsafe vault ancestor")
    if create:path.mkdir(mode=0o700,exist_ok=True)
    s=path.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700,"Vault directory must be root-owned 0700")

def sync_dir(path):
    with open_dir(path) as fd:os.fsync(fd)

def write_journal(folder,obj):
    tmp=folder/(".journal-"+secrets.token_hex(8))
    try:
        with tmp.open("xb") as f:
            f.write(json.dumps(obj,ensure_ascii=False,sort_keys=True).encode()+b"\n")
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,folder/"journal.json")
        sync_dir(folder)
    finally:tmp.unlink(missing_ok=True)

def read_journal(folder):
    safe_private(folder)
    obj=json.loads(read_small(folder,"journal.json",64*1024))
    require(obj.get("schema")==1 and obj.get("id")==folder.name and obj.get("state") in ("prepared","replaced","rolled_back"),"Invalid journal")
    require(obj.get("brand") in SOURCES and isinstance(obj.get("path"),str),"Invalid journal target")
    _,prefix=SOURCES[obj["brand"]]
    parts(obj["path"]);parts(obj["source"])
    require(obj["path"]==prefix+"/"+obj["source"],"Invalid journal path")
    require(SHA.fullmatch(obj["old_sha"]) and SHA.fullmatch(obj["new_sha"]),"Invalid journal hashes")
    return obj

def load_review(brand,rel,report_sha):
    require(brand in SOURCES and isinstance(report_sha,str) and SHA.fullmatch(report_sha),"Invalid audit identity")
    raw=read_small(DATA/"inventory","replacement-audit-"+brand.lower()+".json",2*1024*1024)
    require(hashlib.sha256(raw).hexdigest()==report_sha,"Audit report SHA mismatch")
    obj=json.loads(raw)
    require(obj.get("schema")==1 and obj.get("brand")==brand and obj.get("mode")=="read_only" and obj.get("scope")=="exact_path_recovery_conflicts" and obj.get("index_changed") is False,"Invalid or stale audit")
    require(isinstance(obj.get("rows"),list) and len(obj["rows"])<=100,"Invalid audit rows")
    rows=[x for x in obj["rows"] if x.get("path")==rel]
    require(len(rows)==1,"Select one audited path")
    row=rows[0];source,prefix=SOURCES[brand]
    parts(rel);parts(row["source"])
    require(rel==prefix+"/"+row["source"],"Recovery path mismatch")
    require(row.get("decision")=="unindexed_replacement_review" and row.get("index") is None and row.get("ledger_status") is None and row.get("same_model_duplicate") is False,"Only unindexed conflicts are supported")
    old,new=row["original"],row["recovery"]
    require(old.get("state")=="invalid_structure" and old.get("reason") in ("missing_eof","invalid_header") and new.get("state")=="valid" and type(new.get("pages")) is int and new["pages"]>0,"Unsupported or unproven structural failure")
    for x in (old,new):
        require(isinstance(x.get("sha256"),str) and SHA.fullmatch(x["sha256"]) and isinstance(x.get("signature"),list) and len(x["signature"])==4,"Missing file identity")
    require(old["sha256"]!=new["sha256"],"Identical content")
    return row

def copy_bytes(src,out,sha,size):
    src.seek(0);h=hashlib.sha256();total=0
    for b in iter(lambda:src.read(1024*1024),b""):
        total+=len(b);require(total<=size,"Source grew");h.update(b);out.write(b)
    require(total==size and h.hexdigest()==sha,"Copy digest mismatch")
    out.flush();os.fsync(out.fileno())

def old_metadata(f):
    st=os.fstat(f.fileno())
    # Do not silently lose extended ACLs/xattrs or modify a hard-linked inode.
    require(st.st_nlink==1 and not os.listxattr(f.fileno()),"Original has hard links, ACLs or extended attributes; technician review required")
    mode=stat.S_IMODE(st.st_mode)
    require(not mode&0o7111,"Original has executable or special mode bits")
    return {"uid":st.st_uid,"gid":st.st_gid,"mode":mode,"mtime_ns":st.st_mtime_ns,"atime_ns":st.st_atime_ns}

def transactions():
    safe_private(VAULT,create=True)
    out=[]
    for p in sorted(VAULT.iterdir()):
        if TXID.fullmatch(p.name):
            out.append((p,read_journal(p)))
    return out

def room(size,new_size):
    rows=transactions()
    require(len(rows)<MAX_TRANSACTIONS,"Vault transaction limit reached; archive verified older transactions offline")
    require(not any(j["state"]=="prepared" for _,j in rows),"Resolve interrupted transaction first")
    total=0
    for folder,_ in rows:
        with open_dir(folder) as fd,read_file(fd,"original.bin") as f:
            total+=os.fstat(f.fileno()).st_size
    require(total+size<=MAX_VAULT and shutil.disk_usage(VAULT).free>=size+RESERVE,"Insufficient private backup capacity")
    require(shutil.disk_usage(ROOT).free>=new_size+RESERVE,"Insufficient source storage")
    if ROOT.stat().st_dev==VAULT.stat().st_dev:
        require(shutil.disk_usage(ROOT).free>=size+new_size+RESERVE,"Insufficient shared-filesystem capacity")

def replace_from(src,dfd,name,tx,sha,size,meta,current_sha,current_sig):
    tmp=".multitek-replacement-"+tx
    fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=dfd)
    try:
        with os.fdopen(fd,"wb") as out:
            copy_bytes(src,out,sha,size)
            require(not os.listxattr(out.fileno()),"Destination inherited ACL or extended attributes; technician review required")
            os.fchown(out.fileno(),meta["uid"],meta["gid"])
            os.fchmod(out.fileno(),meta["mode"])
            if "mtime_ns" in meta:os.utime(out.fileno(),ns=(meta["atime_ns"],meta["mtime_ns"]))
            os.fsync(out.fileno())
        with read_file(dfd,name) as active:
            before=fingerprint(active)
            require(before["sha"]==current_sha and before["signature"]==current_sig,"Destination changed; stop")
        # Cooperative writers are excluded by locks; external writers must be stopped.
        os.replace(tmp,name,src_dir_fd=dfd,dst_dir_fd=dfd)
        os.fsync(dfd)
    finally:
        try:os.unlink(tmp,dir_fd=dfd)
        except FileNotFoundError:pass

def apply(brand,rel,report_sha,confirmed,preview=False):
    require(confirmed=="REPLACE" or preview,"Explicit REPLACE confirmation required")
    row=load_review(brand,rel,report_sha)
    source,_=SOURCES[brand]
    with lock(".incremental.lock"),lock(".bulk-index.lock"):
        assert_idle()
        check_index(rel,row["recovery"]["sha256"])
        with parent_fd(ROOT,rel) as (dfd,dname),read_file(dfd,dname) as original,parent_fd(source,row["source"]) as (sfd,sname),read_file(sfd,sname) as recovery:
            meta=old_metadata(original)
            old=checked_sig(original,row["original"])
            new=checked_sig(recovery,row["recovery"])
            require(not(old["header"] and old["eof"]) and new["header"] and new["eof"],"Structural checks do not support replacement")
            room(old["signature"][0],new["signature"][0])
            if preview:
                return {"status":"eligible","path":rel,"old_bytes":old["signature"][0],"new_bytes":new["signature"][0]}
            tx=secrets.token_hex(16)
            folder=VAULT/tx;folder.mkdir(mode=0o700)
            sync_dir(VAULT)
            with (folder/"original.bin").open("xb") as out:
                copy_bytes(original,out,old["sha"],old["signature"][0])
            with open_dir(folder) as fd,read_file(fd,"original.bin") as backup:
                require(fingerprint(backup)["sha"]==old["sha"],"Backup verification failed")
            obj={"schema":1,"id":tx,"state":"prepared","brand":brand,"path":rel,"source":row["source"],
                 "old_sha":old["sha"],"new_sha":new["sha"],"old_metadata":meta,
                 "report_sha":report_sha,"created_at":datetime.now(timezone.utc).isoformat()}
            write_journal(folder,obj)
            replacement_meta={k:meta[k] for k in ("uid","gid","mode")}
            replace_from(recovery,dfd,dname,tx,new["sha"],new["signature"][0],replacement_meta,old["sha"],old["signature"])
            with read_file(dfd,dname) as active:
                require(fingerprint(active)["sha"]==new["sha"],"Replacement verification failed")
            obj["state"]="replaced";write_journal(folder,obj)
            return {"status":"replaced","transaction":tx,"path":rel,"next":"Review, scan and approve separately; rollback only before indexing"}

def rollback(tx,confirmed):
    require(isinstance(tx,str) and TXID.fullmatch(tx) and confirmed=="ROLLBACK","Explicit ROLLBACK confirmation required")
    safe_private(VAULT)
    folder=VAULT/tx
    with lock(".incremental.lock"),lock(".bulk-index.lock"):
        assert_idle()
        obj=read_journal(folder)
        check_index(obj["path"])
        require(obj["state"] in ("prepared","replaced","rolled_back"),"Invalid transaction state")
        with open_dir(folder) as bfd,read_file(bfd,"original.bin") as original,parent_fd(ROOT,obj["path"]) as (dfd,dname),read_file(dfd,dname) as active:
            old=fingerprint(original);current=fingerprint(active)
            require(old["sha"]==obj["old_sha"],"Original backup checksum mismatch")
            require(current["sha"] in (obj["old_sha"],obj["new_sha"]),"Current PDF changed; manual review required")
            require(obj["state"]!="rolled_back" or current["sha"]==obj["old_sha"],"Rolled-back target changed")
            if current["sha"]==obj["new_sha"]:
                require(shutil.disk_usage(ROOT).free>=old["signature"][0]+RESERVE,"Insufficient space for rollback")
                # A crash before rename may leave a private temporary file. Use a
                # fresh name and leave old temporary files for technician review.
                replace_from(original,dfd,dname,secrets.token_hex(16),old["sha"],old["signature"][0],obj["old_metadata"],current["sha"],current["signature"])
            with read_file(dfd,dname) as restored:
                require(fingerprint(restored)["sha"]==old["sha"],"Rollback verification failed")
            obj["state"]="rolled_back";write_journal(folder,obj)
            return {"status":"rolled_back","transaction":tx,"path":obj["path"]}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    for name in ("check","apply"):
        p=sub.add_parser(name)
        p.add_argument("--brand",choices=tuple(SOURCES),required=True)
        p.add_argument("--path",required=True)
        p.add_argument("--report-sha",required=True)
        if name=="apply":p.add_argument("--confirm",required=True)
    p=sub.add_parser("rollback");p.add_argument("--transaction",required=True);p.add_argument("--confirm",required=True)
    sub.add_parser("list")
    args=parser.parse_args()
    require(os.geteuid()==0 and MOUNT.is_mount(),"Administrator and mounted storage required")
    os.umask(0o077)
    if args.action=="list":
        result=[{"transaction":j["id"],"path":j["path"],"status":j["state"]} for _,j in transactions()]
    elif args.action=="rollback":
        result=rollback(args.transaction,args.confirm)
    else:
        result=apply(args.brand,args.path,args.report_sha,getattr(args,"confirm",None),preview=args.action=="check")
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=="__main__":
    try:main()
    except (ValueError,OSError,sqlite3.Error,KeyError,TypeError) as exc:
        print("STOP:",exc,file=sys.stderr)
        raise SystemExit(1)
