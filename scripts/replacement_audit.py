#!/usr/bin/env python3
"""v0.8.5-A: read-only integrity and exact-path recovery comparison.

Only report files in the existing inventory directory are written. Never alter
original PDFs, approval manifests, policy, indexes, caches, or job state.
"""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import admin_server as a
import manual_index as m
from import_recovery import recovery_roots, destination
from maintenance import atomic_json, now
from incremental import lock

MAX_PLAN=16*1024*1024
MAX_PDF=512*1024*1024
MAX_ROWS=100
NAME=re.compile(r"recovery-(jack|juki)-[0-9]{8}-[0-9]{6}\.json")
REPORT_NAMES={brand:"replacement-audit-"+brand.lower()+".json" for brand in ("JACK","JUKI")}

def signature(path):
    return list(m.signature(path.stat()))

def inspect_pdf(root,rel):
    """Distinguish structural failures from unreadable/uncertain files.
    Header/EOF and pdfinfo are basic integrity checks, not full rendering tests.
    """
    result={"state":"unavailable","sha256":None,"pages":None,"signature":None}
    try:
        path=m.safe_path(root,rel)
        before=signature(path)
        result["signature"]=before
        size=before[0]
        if size>MAX_PDF:
            result.update(state="inconclusive",reason="size_limit")
            return result
        h=hashlib.sha256()
        with path.open("rb") as f:
            if list(m.signature(os.fstat(f.fileno())))!=before:
                raise ValueError("File changed before read")
            header=f.read(1024)
            f.seek(max(0,size-65536))
            tail=f.read(65536)
            f.seek(0)
            total=0
            for block in iter(lambda:f.read(1024*1024),b""):
                total+=len(block)
                if total>MAX_PDF or total>size:
                    raise ValueError("File grew during read")
                h.update(block)
            if total!=size or list(m.signature(os.fstat(f.fileno())))!=before:
                raise ValueError("File changed during read")
        result["sha256"]=h.hexdigest()
        if not header.startswith(b"%PDF-"):
            result.update(state="invalid_structure",reason="invalid_header")
        elif b"%%EOF" not in tail:
            result.update(state="invalid_structure",reason="missing_eof")
        else:
            try:
                proc=subprocess.run(["pdfinfo",str(path)],capture_output=True,
                    text=True,errors="replace",timeout=45,
                    env={**os.environ,"LC_ALL":"C"})
                found=re.search(r"^Pages:\s+([1-9]\d*)\s*$",proc.stdout,re.M)
                stderr=proc.stderr
                if re.search(r"Incorrect password|encrypted",stderr,re.I):
                    result.update(state="inconclusive",reason="encrypted_or_password")
                elif re.search(r"Couldn't (?:read xref|find trailer)|Illegal character|Command token too long|Syntax Error",stderr,re.I):
                    result.update(state="invalid_structure",reason="pdfinfo_structure_error")
                elif proc.returncode!=0 or not found:
                    result.update(state="inconclusive",reason="pdfinfo_failed")
                elif stderr.strip():
                    result.update(state="inconclusive",reason="pdfinfo_warning")
                else:
                    result.update(state="valid",reason="basic_checks_passed",pages=int(found[1]))
            except (OSError,subprocess.SubprocessError):
                result.update(state="inconclusive",reason="pdfinfo_unavailable_or_timeout")
        if signature(m.safe_path(root,rel))!=before:
            result.update(state="changed",reason="changed_during_inspection",sha256=None,pages=None)
        return result
    except (OSError,ValueError):
        result.update(state="unavailable",reason="missing_unsafe_or_unreadable",sha256=None,pages=None)
        return result

def read_plan(inventory,path,expected_sha):
    if not isinstance(expected_sha,str) or not m.ID.fullmatch(expected_sha):
        raise ValueError("Expected plan SHA-256 is required")
    match=NAME.fullmatch(path.name)
    if not match or path.parent.resolve()!=inventory.resolve() or path.is_symlink() or not path.is_file():
        raise ValueError("Use a generated recovery plan in inventory")
    with path.open("rb") as f:
        raw=f.read(MAX_PLAN+1)
    if len(raw)>MAX_PLAN or hashlib.sha256(raw).hexdigest()!=expected_sha:
        raise ValueError("Plan size or SHA mismatch")
    obj=json.loads(raw)
    brand=match[1].upper()
    if not isinstance(obj,dict) or obj.get("schema")!=1 or obj.get("brand")!=brand or not isinstance(obj.get("skipped"),list):
        raise ValueError("Invalid recovery plan")
    selected={}
    _,prefix=recovery_roots()[brand]
    for row in obj["skipped"]:
        if not isinstance(row,dict):
            raise ValueError("Invalid skipped row")
        if row.get("reason")!="replacement_required":
            continue
        rel,source=row.get("path"),row.get("source")
        if not isinstance(rel,str) or not isinstance(source,str) or len(rel)>1024 or len(source)>1024 or rel!=(prefix/Path(source)).as_posix() or not rel.startswith(prefix.as_posix()+"/") or rel in selected:
            raise ValueError("Invalid or duplicate replacement path")
        selected[rel]=source
    if len(selected)>MAX_ROWS:
        raise ValueError("Too many replacement candidates for a single audit")
    return brand,selected

def index_context(live):
    """Capture only metadata, release the read connection before PDF I/O."""
    before=signature(live)
    with closing(a.read_db(live)) as c:
        c.execute("BEGIN")
        docs={r[0]:{"id":r[1],"sha256":r[2],"signature":list(r[3:7]),
                    "pages":r[7],"missing":r[8],"brand":r[9],"model":r[10]}
              for r in c.execute("SELECT rel,id,sha,bytes,mtime,dev,ino,pages,missing,brand,model FROM docs")}
        tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        reserved={}
        for table in ("bulk_done","incremental_done"):
            if table in tables:
                for rel,status in c.execute("SELECT rel,status FROM "+table):
                    reserved[rel]=status
    if signature(live)!=before:
        raise ValueError("Production index changed while reading; retry audit")
    return before,docs,reserved

def compare(original,recovery,indexed,reserved,duplicate):
    if recovery["state"]!="valid":
        return "recovery_not_ready"
    if original["state"]=="valid" and original["sha256"]==recovery["sha256"]:
        return "identical"
    if original["state"] in ("unavailable","changed","inconclusive"):
        return "original_needs_review"
    if reserved=="duplicate" or duplicate:
        return "duplicate_or_shared_index_review"
    if original["state"]=="valid":
        return "different_valid_pdf"
    if original["state"]=="invalid_structure":
        if indexed is not None or reserved is not None:
            return "indexed_replacement_review"
        return "unindexed_replacement_review"
    return "original_needs_review"

def audit(root,source,live,brand,selected,plan_sha):
    before,docs,reserved=index_context(live)
    started=now()
    by_scope={}
    for rel,d in docs.items():
        by_scope.setdefault((d["sha256"],d["brand"],d["model"]),[]).append(rel)
    rows=[]
    for rel,srel in sorted(selected.items()):
        # Same approved destination rules as append-only recovery importer.
        destination(root,rel)
        original=inspect_pdf(root,rel)
        recovered=inspect_pdf(source,srel)
        idx=docs.get(rel)
        parts=Path(rel).parts
        scope=(recovered["sha256"],parts[0][:100],parts[1][:160] if len(parts)>2 else "")
        duplicates=[p for p in by_scope.get(scope,[]) if p!=rel]
        decision=compare(original,recovered,idx,reserved.get(rel),duplicates)
        index_match=(original["sha256"]==idx["sha256"] and original["signature"]==idx["signature"]) if idx else None
        rows.append({"path":rel,"source":srel,"original":original,"recovery":recovered,
                     "index":idx,"index_matches_original":index_match,
                     "ledger_status":reserved.get(rel),"same_model_duplicate":bool(duplicates),
                     "decision":decision})
    after=signature(live)
    return {"schema":1,"brand":brand,"started_at":started,"completed_at":now(),
            "plan_sha256":plan_sha,"base_signature":before,"index_changed":before!=after,
            "counts":dict(Counter(x["decision"] for x in rows)),"rows":rows,
            "mode":"read_only","scope":"exact_path_recovery_conflicts"}

def report_status(inventory,live):
    """Bounded report reader only; never inspect PDFs from a web request."""
    reports=[]
    for brand,name in REPORT_NAMES.items():
        p=inventory/name
        if p.is_symlink() or not p.is_file():
            continue
        try:
            with p.open("rb") as f:
                raw=f.read(2*1024*1024+1)
            if len(raw)>2*1024*1024:
                continue
            obj=json.loads(raw)
            if obj.get("schema")!=1 or obj.get("brand")!=brand or obj.get("mode")!="read_only" or obj.get("scope")!="exact_path_recovery_conflicts" or not isinstance(obj.get("rows"),list) or len(obj["rows"])>MAX_ROWS:
                continue
            rows=[]
            for row in obj["rows"]:
                # Expose only operational fields, no full index rows/hashes.
                rows.append({"path":str(row["path"])[:1024],"decision":str(row["decision"])[:80],
                             "original_state":str(row["original"]["state"])[:80],
                             "recovery_state":str(row["recovery"]["state"])[:80],
                             "original_pages":row["original"]["pages"],
                             "recovery_pages":row["recovery"]["pages"],
                             "indexed":row["index"] is not None,
                             "index_matches_original":row["index_matches_original"]})
            reports.append({"brand":brand,"completed_at":str(obj["completed_at"])[:60],
                            "stale":bool(obj.get("index_changed")) or obj.get("base_signature")!=signature(live),
                            "rows":rows})
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            continue
    return reports

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan",type=Path,required=True)
    parser.add_argument("--plan-sha",required=True)
    args=parser.parse_args()
    if os.geteuid()==0:
        raise SystemExit("Run as the service user, not root")
    os.umask(0o077)
    a.storage_guard()
    if not shutil.which("pdfinfo"):
        raise SystemExit("pdfinfo unavailable")
    root=m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
    inventory=a.DATA/"inventory"
    if inventory.is_symlink() or not inventory.is_dir() or inventory.resolve().parent!=a.DATA.resolve() or not root.is_relative_to(a.MOUNT.resolve()):
        raise SystemExit("Unsafe inventory or manual root")
    brand,selected=read_plan(inventory,args.plan,args.plan_sha)
    source,_=recovery_roots()[brand]
    if source.is_symlink() or not source.is_dir() or not source.resolve().is_relative_to(a.MOUNT.resolve()) or source.resolve().is_relative_to(root):
        raise SystemExit("Unsafe recovery directory")
    report=inventory/REPORT_NAMES[brand]
    # Separate audit lock; never hold incremental or bulk worker locks.
    with lock(inventory/".replacement-audit.lock"):
        result=audit(root,source.resolve(),a.LIVE,brand,selected,args.plan_sha)
        atomic_json(report,result)
    print(json.dumps({"report":str(report),"counts":result["counts"],
                      "index_changed":result["index_changed"],
                      "rows":[{"path":x["path"],"decision":x["decision"],
                               "original":x["original"]["state"],"recovery":x["recovery"]["state"],
                               "indexed":x["index"] is not None} for x in result["rows"]]},
                     ensure_ascii=False,indent=2))
    print("Read-only audit complete. No replacement or publication performed.")

if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,KeyError,TypeError) as e:
        raise SystemExit("Audit failed: "+str(e))
