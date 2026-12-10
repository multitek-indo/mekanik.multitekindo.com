#!/usr/bin/python3
"""Administrator-only no-overwrite copy of a reviewed recovery plan.

Install a reviewed, pinned copy in a root-owned directory. Never execute the
service user's mutable checkout as root. No application imports, no shell,
no database writes, no ACL changes, no automatic publishing.
"""
import argparse
from contextlib import ExitStack, contextmanager, closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import sqlite3
import stat
import sys

MOUNT=Path("/home/office.multititekindo.com")
ROOT=MOUNT/"port3/MANUAL BOOK"
DATA=MOUNT/"mechanic-hub-data"
SOURCES={"JACK":(MOUNT/"httrack-recovery/JACK-api/files","JACK"),
         "JUKI":(MOUNT/"httrack-recovery/JUKI-httrack","JUKI/Manual-Juki")}
BLOCKED={"software","private","restricted","firmware","eeprom",".git"}
MAX=512*1024*1024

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

def sha_pdf(f,size=None):
    s=os.fstat(f.fileno())
    require(5<=s.st_size<=MAX and (size is None or s.st_size==size),"Invalid PDF size")
    f.seek(0)
    require(f.read(5)==b"%PDF-","Invalid PDF header")
    f.seek(max(0,s.st_size-65536))
    require(b"%%EOF" in f.read(),"Missing PDF EOF")
    f.seek(0)
    sha=hashlib.file_digest(f,"sha256").hexdigest()
    t=os.fstat(f.fileno())
    require((s.st_size,s.st_mtime_ns,s.st_ino,s.st_dev)==(t.st_size,t.st_mtime_ns,t.st_ino,t.st_dev),"File changed")
    return sha

def existing(fd,name,sha):
    try:
        with read_file(fd,name) as f:
            require(sha_pdf(f)==sha,"Existing file differs; no overwrite")
            return True
    except FileNotFoundError:
        return False

@contextmanager
def lock(name):
    # These locks are created by the existing non-root index/plan code.
    # Never create root-owned lock files in the application's data directory.
    with open_dir(DATA/"database") as fd:
        handle=os.open(name,os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        try:
            require(stat.S_ISREG(os.fstat(handle).st_mode),"Invalid lock file")
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            yield
        finally:os.close(handle)

def known():
    manifest=json.loads(read_small(DATA/"inventory","full-approved.json",64*1024*1024))
    require(manifest.get("schema")==1,"Invalid approval manifest")
    reserved={x["path"] for x in manifest["documents"]}
    hashes=set()
    db=DATA/"database/manuals.sqlite"
    require(db.is_file() and not db.is_symlink(),"Invalid production database")
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
        for rel,sha,brand,model in c.execute("SELECT rel,sha,brand,model FROM docs"):
            reserved.add(rel);hashes.add((sha,brand,model))
        for table in ("bulk_done","incremental_done"):
            if c.execute("SELECT 1 FROM sqlite_master WHERE name=?",(table,)).fetchone():
                reserved.update(r[0] for r in c.execute("SELECT rel FROM "+table))
    return reserved,hashes

def preflight(plan):
    require(plan.get("schema")==1 and plan.get("brand") in SOURCES,"Invalid plan")
    rows=plan.get("documents")
    require(isinstance(rows,list) and 1<=len(rows)<=20,"Select 1–20 PDFs")
    source,prefix=SOURCES[plan["brand"]]
    reserved,hashes=known()
    seen=set()
    for r in rows:
        require(isinstance(r,dict) and set(r)=={"source","path","sha256","bytes"},"Invalid row")
        rel=r["path"];sr=r["source"];sha=r["sha256"];size=r["bytes"]
        p=parts(rel);parts(sr)
        require(rel==prefix+"/"+sr and rel not in reserved and rel not in seen,"Reserved, duplicate or mismatched path")
        require(isinstance(sha,str) and re.fullmatch("[a-f0-9]{64}",sha) and type(size) is int and 5<=size<=MAX,"Invalid SHA or size")
        with parent_fd(source,sr) as (sfd,sname),read_file(sfd,sname) as src:
            require(sha_pdf(src,size)==sha,"Source SHA mismatch")
        with parent_fd(ROOT,rel) as (dfd,dname):
            present=existing(dfd,dname,sha)
            scope=(sha,p[0][:100],p[1][:160] if len(p)>2 else "")
            require(present or scope not in hashes,"Same-model duplicate; regenerate plan")
        seen.add(rel);hashes.add(scope)
    return source,rows

def copy_one(source,row,uid,gid):
    rel=row["path"];sha=row["sha256"];size=row["bytes"]
    with parent_fd(source,row["source"]) as (sfd,sname),read_file(sfd,sname) as src,parent_fd(ROOT,rel) as (dfd,dname):
        require(sha_pdf(src,size)==sha,"Source changed")
        if existing(dfd,dname,sha):
            print("EXISTING",rel,flush=True);return False
        tmp=".recovery-admin-"+secrets.token_hex(16)
        handle=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=dfd)
        try:
            with os.fdopen(handle,"wb") as out:
                src.seek(0);h=hashlib.sha256();total=0
                for b in iter(lambda:src.read(1024*1024),b""):
                    total+=len(b)
                    require(total<=size,"Source grew during copy")
                    h.update(b);out.write(b)
                require(total==size and h.hexdigest()==sha,"Copy SHA mismatch")
                out.flush()
                os.fchown(out.fileno(),uid,gid)
                os.fchmod(out.fileno(),0o640)
                os.fsync(out.fileno())
            # No-overwrite even if another writer created a destination.
            os.link(tmp,dname,src_dir_fd=dfd,dst_dir_fd=dfd,follow_symlinks=False)
            os.fsync(dfd)
            print("COPIED",rel,flush=True);return True
        finally:
            os.unlink(tmp,dir_fd=dfd)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan",type=Path,required=True)
    p.add_argument("--confirm-sha",required=True)
    args=p.parse_args()
    require(os.geteuid()==0,"Administrator only")
    require(MOUNT.is_mount(),"Storage not mounted")
    require(args.plan.parent==DATA/"inventory" and re.fullmatch(r"recovery-(?:jack|juki)-[0-9]{8}-[0-9]{6}\.json",args.plan.name),"Use a generated recovery plan in inventory")
    raw=read_small(DATA/"inventory",args.plan.name,16*1024*1024)
    require(hashlib.sha256(raw).hexdigest()==args.confirm_sha,"Reviewed plan SHA mismatch")
    plan=json.loads(raw)
    os.umask(0o077)
    # Keep source tree read-only for the web user: owner root, group mekanik.
    # Existing files and directory ACLs are unchanged.
    gid=pwd.getpwnam("mekanik").pw_gid
    with lock(".incremental.lock"),lock(".bulk-index.lock"):
        job=DATA/"database/incremental-job.json"
        if job.exists():
            s=json.loads(read_small(job.parent,job.name,4*1024*1024))
            require(s.get("status") in ("idle","published","failed","discarded"),"Finish current incremental batch")
        require(not (DATA/"database/full-ocr-stage.sqlite.work.sqlite").exists(),"Full checkpoint active")
        source,rows=preflight(plan)
        count=sum(copy_one(source,r,0,gid) for r in rows)
        print("COPY COMPLETE:",count,"new;",len(rows)-count,"already present",flush=True)
    print("No database or ACL changes. Run the non-root importer with the same reviewed plan to validate and queue OCR.")

if __name__=="__main__":
    try:main()
    except (ValueError,OSError,sqlite3.Error,KeyError,TypeError) as exc:
        print("ABORT:",exc,file=sys.stderr)
        raise SystemExit(1)
