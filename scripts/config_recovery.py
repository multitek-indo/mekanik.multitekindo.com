#!/usr/bin/env python3
"""Root-only, fixed-scope configuration snapshots. Never execute from a service-writable checkout."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

BASE=Path("/var/backups/multitek-mechanic-config")
KEEP=5
LIMIT=1024*1024
STAMP=re.compile(r"\d{8}T\d{6}-\d{6}Z")
UNITS=("hub.service","admin.service","incremental.service","incremental.timer","scan.service","scan.timer","backup.service","backup.timer")
ETC=Path("/etc")
FILES={"hub-env":ETC/"multitek-mechanic-hub.env","admin-env":ETC/"multitek-mechanic-admin.env"}
for unit in UNITS:
    FILES[unit]=ETC/"systemd/system"/("multitek-mechanic-"+unit)

def safe_dir(path):
    for p in (path,*path.parents):
        st=p.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:
            raise ValueError("Unsafe configuration directory: "+str(p))

def inventory():
    files=dict(FILES)
    for unit in UNITS:
        folder=ETC/"systemd/system"/("multitek-mechanic-"+unit+".d")
        if not folder.exists() and not folder.is_symlink():
            continue
        safe_dir(folder)
        for p in sorted(folder.iterdir()):
            if re.fullmatch(r"[A-Za-z0-9_.-]{1,100}\.conf",p.name):
                files[unit+".d/"+p.name]=p
    return files

def read_config(p):
    safe_dir(p.parent)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:
            raise ValueError("Unsafe configuration file: "+str(p))
        raw=f.read(LIMIT+1)
        if len(raw)>LIMIT:
            raise ValueError("Configuration file exceeds size limit: "+str(p))
    return raw,{"mode":stat.S_IMODE(st.st_mode),"gid":st.st_gid}

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def write_private(path,raw):
    with path.open("xb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    path.chmod(0o600)

def sync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def snapshots():
    return sorted((p for p in BASE.iterdir() if STAMP.fullmatch(p.name) and p.is_dir() and not p.is_symlink()),key=lambda p:p.name,reverse=True)

def prune(preserve=()):
    paths=snapshots()
    keep={p.name for p in paths if p.name in preserve}
    for p in paths:
        if len(keep)>=KEEP:break
        keep.add(p.name)
    for p in paths:
        if p.name not in keep:
            # Only remove our exact, validated snapshot layout; never follow links.
            try:
                manifest=load_manifest(p)
                names={"manifest.json"}|{v["blob"] for v in manifest["files"].values()}
                if {x.name for x in p.iterdir()}!=names:
                    continue
                for name in names:
                    (p/name).unlink()
                p.rmdir()
            except (OSError,ValueError,KeyError,TypeError):
                print("Skipped unsafe or unreadable old snapshot:",p.name)

def backup(preserve=()):
    stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S-%fZ")
    temp=Path(tempfile.mkdtemp(prefix=".config-",dir=BASE))
    try:
        entries={}
        for key,p in inventory().items():
            if not p.exists() and not p.is_symlink():
                continue
            raw,attrs=read_config(p)
            blob=digest(key.encode())+".bin"
            write_private(temp/blob,raw)
            entries[key]={"blob":blob,"sha256":digest(raw),**attrs}
        if not entries:
            raise ValueError("No Multitek configuration files found")
        write_private(temp/"manifest.json",json.dumps({"schema":1,"files":entries},sort_keys=True).encode())
        sync_dir(temp)
        os.rename(temp,BASE/stamp)
        sync_dir(BASE)
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    prune((*preserve,stamp))
    return stamp

def load_manifest(folder):
    safe_dir(folder)
    if folder.stat().st_mode&0o077:
        raise ValueError("Snapshot must be private")
    raw,_=read_config(folder/"manifest.json")
    data=json.loads(raw)
    if data.get("schema")!=1 or not isinstance(data.get("files"),dict):
        raise ValueError("Invalid configuration snapshot")
    for key,e in data["files"].items():
        if e["blob"]!=digest(key.encode())+".bin" or not re.fullmatch(r"[a-f0-9]{64}",e["sha256"]) or type(e["mode"]) is not int or e["mode"]&~0o777 or e["mode"]&0o022 or type(e["gid"]) is not int or e["gid"]<0:
            raise ValueError("Invalid snapshot entry")
    return data

def resolve_key(key):
    if key in FILES:
        return FILES[key]
    unit,sep,name=key.partition(".d/")
    if sep and unit in UNITS and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}\.conf",name):
        return ETC/"systemd/system"/("multitek-mechanic-"+unit+".d")/name
    raise ValueError("Unsupported configuration file")

def restore(snapshot,key,confirmed):
    if confirmed!="RESTORE" or not STAMP.fullmatch(snapshot):
        raise ValueError("Explicit RESTORE confirmation required")
    folder=BASE/snapshot
    entry=load_manifest(folder)["files"].get(key)
    if not entry:
        raise ValueError("File not present in selected snapshot")
    p=resolve_key(key)
    safe_dir(p.parent)
    raw,_=read_config(folder/entry["blob"])
    if digest(raw)!=entry["sha256"]:
        raise ValueError("Snapshot checksum mismatch")
    if p.exists() or p.is_symlink():
        read_config(p)
    safety=backup(preserve=(snapshot,))
    fd,name=tempfile.mkstemp(prefix=".multitek-restore-",dir=p.parent)
    tmp=Path(name)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(raw)
            os.fchown(f.fileno(),0,entry["gid"])
            os.fchmod(f.fileno(),entry["mode"])
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,p)
        sync_dir(p.parent)
    finally:
        tmp.unlink(missing_ok=True)
    prune((safety,))
    return safety

@contextmanager
def exclusive():
    safe_dir(BASE.parent)
    BASE.mkdir(mode=0o700,exist_ok=True)
    safe_dir(BASE)
    if BASE.stat().st_mode&0o077:
        raise ValueError("Snapshot directory must be mode 0700")
    fd=os.open(BASE/".lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(fd,"a+b") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError("Invalid lock")
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield

def main():
    if os.geteuid()!=0:
        raise SystemExit("Run only as root")
    os.umask(0o077)
    parser=argparse.ArgumentParser(description="Private Multitek configuration recovery; no service restart")
    sub=parser.add_subparsers(dest="action",required=True)
    sub.add_parser("backup")
    sub.add_parser("list")
    r=sub.add_parser("restore")
    r.add_argument("--snapshot",required=True)
    r.add_argument("--file",required=True)
    r.add_argument("--confirm",required=True)
    args=parser.parse_args()
    with exclusive():
        if args.action=="backup":
            print("Configuration snapshot:",backup())
        elif args.action=="list":
            for p in snapshots():
                print(p.name,":",", ".join(sorted(load_manifest(p)["files"])))
        else:
            print("Restored",args.file,"; safety snapshot:",restore(args.snapshot,args.file,args.confirm))
            print("No services restarted. Verify configuration before daemon-reload or restart.")

if __name__=="__main__":
    main()
