#!/usr/bin/env python3
"""Review and import recovered PDFs, append-only. No automatic public release."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import sys

import admin_server as a
import incremental as i
import manual_index as m
from maintenance import atomic_json, scan
from recover_jack import validate

LIMIT=20

def recovery_roots():
    base=a.MOUNT/"httrack-recovery"
    return {"JACK":(base/"JACK-api/files",Path("JACK")),
            "JUKI":(base/"JUKI-httrack",Path("JUKI/Manual-Juki"))}

def stable_pdf(root,rel):
    p=m.safe_path(root,rel)
    sig=m.signature(p.stat())
    if not validate(p):
        raise ValueError("PDF failed integrity check")
    sha=m.digest(p)
    if m.signature(p.stat())!=sig:
        raise ValueError("PDF changed during validation")
    return p,sha

def destination(root,rel,create=False):
    parts=Path(rel).parts
    if not parts or Path(rel).is_absolute() or any(x in (".","..") or x.startswith(".") or "\\" in x or x.casefold() in m.BLOCKED for x in parts) or Path(rel).suffix.lower()!=".pdf":
        raise ValueError("Unsafe destination")
    p=root
    for part in parts[:-1]:
        p=p/part
        if p.is_symlink():
            raise ValueError("Symlink destination")
        if create:
            p.mkdir(mode=0o750,exist_ok=True)
        if p.exists() and not p.is_dir():
            raise ValueError("Destination parent is not a directory")
    out=p/parts[-1]
    if out.is_symlink() or not out.resolve().is_relative_to(root):
        raise ValueError("Unsafe destination")
    return out

def known():
    approved={x["path"] for x in json.loads(a.MANIFEST.read_text())["documents"]}
    hashes=set()
    with closing(a.read_db(a.LIVE)) as c:
        for rel,sha,brand,model in c.execute("SELECT rel,sha,brand,model FROM docs"):
            approved.add(rel)
            hashes.add((sha,brand,model))
        for table in ("bulk_done","incremental_done"):
            if c.execute("SELECT 1 FROM sqlite_master WHERE name=?",(table,)).fetchone():
                approved.update(r[0] for r in c.execute("SELECT rel FROM "+table))
    return approved,hashes

def scope(rel,sha):
    parts=Path(rel).parts
    return sha,parts[0][:100],parts[1][:160] if len(parts)>2 else ""

def plan(root,brand):
    reserved,hashes=known()
    result={"schema":1,"brand":brand,"documents":[],"skipped":[]}
    source,prefix=recovery_roots()[brand]
    if not source.is_dir() or source.is_symlink() or source.resolve().is_relative_to(root) or not source.resolve().is_relative_to(a.MOUNT.resolve()):
        raise ValueError("Recovery folder missing or unsafe")
    source=source.resolve()
    for rel in m.candidates(source):
        target=(prefix/rel).as_posix()
        try:
            p,sha=stable_pdf(source,rel)
            dest=destination(root,target)
            if dest.exists():
                try:
                    existing=m.digest(m.safe_path(root,target))
                except (ValueError,OSError):
                    existing=None
                status="already_present" if existing==sha else "replacement_required"
            elif target in reserved:
                status="reserved_index_path"
            elif scope(target,sha) in hashes:
                status="duplicate_same_model"
            else:
                result["documents"].append({"source":rel,"path":target,"sha256":sha,"bytes":p.stat().st_size})
                hashes.add(scope(target,sha))
                continue
        except (OSError,ValueError) as e:
            status="invalid: "+str(e)[:200]
        result["skipped"].append({"source":rel,"path":target,"reason":status})
    # Existing batch approval supports at most 20. Plan more in subsequent runs.
    result["remaining"]=max(0,len(result["documents"])-LIMIT)
    result["documents"]=result["documents"][:LIMIT]
    return result

def copy_new(src,dst,sha):
    fd,name=tempfile.mkstemp(prefix=".recovery-",dir=dst.parent)
    tmp=Path(name)
    try:
        with os.fdopen(fd,"wb") as out,src.open("rb") as inp:
            shutil.copyfileobj(inp,out,1024*1024)
            out.flush()
            os.fsync(out.fileno())
        if m.digest(tmp)!=sha or not validate(tmp):
            raise ValueError("Copied PDF failed integrity check")
        tmp.chmod(0o640)
        # Atomic no-overwrite publication of the completed file on same filesystem.
        os.link(tmp,dst)
        directory=os.open(dst.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        tmp.unlink(missing_ok=True)

def apply(root,obj):
    if obj.get("schema")!=1 or obj.get("brand") not in recovery_roots() or not isinstance(obj.get("documents"),list) or not 1<=len(obj["documents"])<=LIMIT:
        raise ValueError("Invalid or empty plan")
    reserved,hashes=known()
    source,prefix=recovery_roots()[obj["brand"]]
    if not source.is_dir() or source.is_symlink() or not source.resolve().is_relative_to(a.MOUNT.resolve()) or source.resolve().is_relative_to(root):
        raise ValueError("Unsafe recovery root")
    source=source.resolve()
    prepared=[]; seen=set()
    # Preflight all selected files before copying anything.
    for row in obj["documents"]:
        if set(row)!={"source","path","sha256","bytes"} or not isinstance(row["source"],str) or not isinstance(row["sha256"],str) or not m.ID.fullmatch(row["sha256"]):
            raise ValueError("Invalid row")
        rel=(prefix/row["source"]).as_posix()
        if rel!=row["path"] or rel in seen or rel in reserved:
            raise ValueError("Unapproved or reserved destination")
        p,sha=stable_pdf(source,row["source"])
        if sha!=row["sha256"] or p.stat().st_size!=row["bytes"]:
            raise ValueError("Recovery PDF changed; regenerate plan")
        dst=destination(root,rel)
        if dst.exists() and m.digest(m.safe_path(root,rel))!=sha:
            raise ValueError("Existing file differs; never overwrite")
        if not dst.exists() and scope(rel,sha) in hashes:
            raise ValueError("Duplicate now exists; regenerate plan")
        seen.add(rel);hashes.add(scope(rel,sha));prepared.append((p,rel,sha))
    imported=[]
    for p,rel,sha in prepared:
        dst=destination(root,rel,create=True)
        if dst.exists():
            if m.digest(m.safe_path(root,rel))!=sha:
                raise ValueError("Destination changed")
        else:
            copy_new(p,dst,sha)
        imported.append({"path":rel,"sha256":sha})
        print("IMPORTED",rel,flush=True)
    return imported

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    x=sub.add_parser("plan")
    x.add_argument("--brand",choices=["JACK","JUKI"],default="JACK")
    x.add_argument("--output",type=Path,required=True)
    x=sub.add_parser("apply")
    x.add_argument("--plan",type=Path,required=True)
    x.add_argument("--confirm-sha",required=True,help="SHA256 of reviewed plan; confirms rights to publish all selected documents")
    x.add_argument("--queue",action="store_true",help="Queue imported PDFs for OCR; publication still requires separate Admin confirmation")
    args=p.parse_args()
    if os.geteuid()==0:
        raise SystemExit("Run as the service user, not root")
    os.umask(0o027)
    a.storage_guard()
    root=m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
    if not root.is_relative_to(a.MOUNT.resolve()):
        raise ValueError("Invalid manual root")
    if args.action=="plan":
        with i.lock(i.paths()[2]):
            i.ready_base()
            obj=plan(root,args.brand)
            if args.output.exists():
                raise ValueError("Plan output exists; choose a new name")
            atomic_json(args.output,obj)
        print(json.dumps({"plan":str(args.output),"sha256":hashlib.sha256(args.output.read_bytes()).hexdigest(),"selected":len(obj["documents"]),"remaining":obj["remaining"],"skipped":len(obj["skipped"])},ensure_ascii=False,indent=2))
        return
    raw=args.plan.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=args.confirm_sha:
        raise ValueError("Reviewed plan hash differs")
    obj=json.loads(raw)
    with i.lock(i.paths()[2]):
        with i.lock(a.LIVE.parent/".bulk-index.lock"):
            i.ready_base()
            if i.state()["status"] not in ("idle","published","failed","discarded"):
                raise ValueError("Finish current incremental batch first")
            rows=apply(root,obj)
            scan(root,a.MANIFEST,a.LIVE,a.STAGE,a.WORK,a.DATA/"inventory/maintenance-scan.json")
    print("Import complete; production DB unchanged.",flush=True)
    if args.queue:
        job=i.approve({"documents":rows,"confirmed":True})
        print("QUEUED",job["batch"],flush=True)
    else:
        print("Approve imported candidates in Admin Center.")
if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError) as exc:
        print("ABORT:",exc,file=sys.stderr)
        raise SystemExit(1)
