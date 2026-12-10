#!/usr/bin/env python3
"""Resumable staging index. Never replace the live database."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing, nullcontext

import manual_index as m

EXTRA = """
CREATE TABLE bulk_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE bulk_done(rel TEXT PRIMARY KEY, bytes INTEGER, mtime TEXT, dev TEXT,
 ino TEXT, status TEXT NOT NULL);
"""

def progress(message):
    print(message, file=sys.stderr, flush=True)

def guarded_paths(root, mount, output):
    mount = mount.resolve(strict=True)
    if not os.path.ismount(mount):
        raise ValueError("Storage mount is not mounted")
    output = output.resolve()
    if not root.is_relative_to(mount) or not output.is_relative_to(mount):
        raise ValueError("Source and staging output must be on the specified mount")
    if output.is_relative_to(root):
        raise ValueError("Staging output must be outside manual source")
    live = Path(os.environ.get("MTK_INDEX_DB", str(m.DEFAULT_DB))).resolve()
    if output == live:
        raise ValueError("Use a separate staging output, not MTK_INDEX_DB")
    if not output.parent.is_dir() or output.parent.stat().st_dev != mount.stat().st_dev:
        raise ValueError("Staging parent must exist on the mounted storage")
    return output

def checked_done(c, root):
    done = {}
    for row in c.execute("SELECT rel,bytes,mtime,dev,ino,status FROM bulk_done"):
        rel, size, mtime, dev, ino, status = row
        if m.signature(m.safe_path(root, rel).stat()) != (size, mtime, dev, ino):
            raise ValueError("Checkpoint source changed: "+rel+"; review and use a new staging output")
        done[rel] = status
    return done

def build(root, approval, output, mount, reuse=None, ocr=False, lang="eng"):
    root = root.resolve(strict=True)
    output = guarded_paths(root, mount, output)
    if reuse is not None:
        reuse = reuse.resolve(strict=True)
        if reuse == output or reuse == output.with_name(output.name+".work.sqlite"):
            raise ValueError("Reuse source cannot be staging output")
    raw = approval.read_bytes()
    manifest = json.loads(raw)
    if manifest.get("schema") != 1 or not isinstance(manifest.get("documents"), list):
        raise ValueError("Invalid approval manifest")
    approved = [x for x in manifest["documents"] if x.get("approved") is True]
    if not approved:
        raise ValueError("No approved documents")
    paths = [x.get("path") for x in approved]
    if any(not isinstance(p, str) for p in paths) or len(paths) != len(set(paths)):
        raise ValueError("Invalid or repeated approved path")
    for x in approved:
        if not m.ID.fullmatch(str(x.get("sha256") or "")):
            raise ValueError("Missing approved hash: "+x["path"])
    for tool in ("pdfinfo", "pdftotext", *(("pdftoppm","tesseract") if ocr else ())):
        if not shutil.which(tool):
            raise ValueError("Missing command: "+tool)
    if ocr and not set(lang.split("+")).issubset(set(m.command(["tesseract","--list-langs"]).splitlines())):
        raise ValueError("Missing OCR language pack")
    config = "extract-v1:"+str(ocr)+":"+lang
    fingerprint = hashlib.sha256(raw).hexdigest()
    meta = {"format":"bulk-v1","manifest_sha256":fingerprint,"root":str(root),
            "root_dev":str(root.stat().st_dev),"root_ino":str(root.stat().st_ino),"config":config}
    work = output.with_name(output.name+".work.sqlite")
    lock = output.parent / ".bulk-index.lock"
    failures = []
    with lock.open("a+b") as lockfile:
        try:
            fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another bulk indexing process is running in this directory")
        if output.exists():
            raise ValueError("Completed staging database already exists; use a new output")
        with closing(sqlite3.connect(work, timeout=5)) as c:
            c.execute("PRAGMA journal_mode=DELETE")
            c.execute("PRAGMA synchronous=FULL")
            if not c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone():
                c.executescript("BEGIN;\n"+m.SCHEMA+EXTRA)
                c.executemany("INSERT INTO bulk_meta VALUES(?,?)", meta.items())
                c.commit()
            if dict(c.execute("SELECT key,value FROM bulk_meta")) != meta:
                raise ValueError("Manifest, root or extraction settings changed; use a new output")
            done = checked_done(c, root)
            resumed = len(done)
            seen = set(c.execute("SELECT sha,brand,model FROM docs"))
            progress(f"[resume] {resumed}/{len(approved)} already committed")
            with (closing(m.connect_read(reuse)) if reuse else nullcontext(None)) as prev:
                reusable = {}
                spans = {}
                if prev:
                    for row in prev.execute("SELECT id,sha,pages FROM docs WHERE config=? AND missing=0",(config,)):
                        reusable.setdefault(row["sha"],(row["id"],row["pages"]))
                    if reusable:
                        spans = {r[0]:(r[1],r[2],r[3]) for r in prev.execute("SELECT doc_id,min(rowid),max(rowid),count(*) FROM page_fts GROUP BY doc_id")}
                for i,x in enumerate(approved,1):
                    rel=x["path"]
                    if rel in done:
                        continue
                    progress(f"[index] {i}/{len(approved)} {rel}")
                    try:
                        f=m.safe_path(root,rel)
                        before=m.signature(f.stat())
                        sha=m.digest(f)
                        if sha!=x["sha256"]:
                            raise ValueError("PDF differs from approved SHA-256")
                        brand=str(x.get("brand") or "Lainnya")[:100]
                        model=str(x.get("model") or "")[:160]
                        title=str(x.get("title") or f.stem)[:300]
                        key=(sha,brand,model)
                        status="duplicate" if key in seen else "indexed"
                        with c:
                            if status!="duplicate":
                                doc_id=hashlib.sha256(rel.encode("utf-8")).hexdigest()
                                old=reusable.get(sha)
                                span=spans.get(old[0]) if old else None
                                if old and span and span[2]==old[1] and old[1]>0:
                                    rows=prev.execute("SELECT page,body,method FROM page_fts WHERE rowid BETWEEN ? AND ? AND doc_id=? ORDER BY CAST(page AS INTEGER)",(span[0],span[1],old[0]))
                                    status="reused"
                                else:
                                    rows=m.extract(f,ocr,lang)
                                total=missing=0
                                for page,body,method in rows:
                                    total+=1
                                    missing+=int(method in ("missing","partial") or not body.strip())
                                    c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(doc_id,page,body,m.codes(body),method))
                                if not total or (status=="reused" and total!=old[1]):
                                    raise ValueError("Incomplete page set")
                                c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(doc_id,rel,brand,model,title,*before,sha,total,missing,config))
                            if m.signature(f.stat())!=before or m.digest(f)!=sha:
                                raise ValueError("PDF changed during indexing")
                            c.execute("INSERT INTO bulk_done VALUES(?,?,?,?,?,?)",(rel,*before,status))
                        seen.add(key)
                        done[rel]=status
                    except (OSError,ValueError,subprocess.SubprocessError,sqlite3.Error) as e:
                        failures.append({"path":rel,"reason":str(e)[:240]})
                        progress("[failed] "+rel+": "+str(e)[:240])
            counts=c.execute("SELECT count(*),coalesce(sum(pages),0),coalesce(sum(missing),0) FROM docs").fetchone()
            status_counts=dict(c.execute("SELECT status,count(*) FROM bulk_done GROUP BY status"))
            report={"approved":len(approved),"documents":counts[0],"pages":counts[1],
                    "missing_or_partial_pages":counts[2],"duplicates":status_counts.get("duplicate",0),
                    "reused":status_counts.get("reused",0),"resumed":resumed,"completed":len(done),
                    "failures":failures,"ready":False}
            if failures or len(done)!=len(approved) or counts[0]==0:
                progress("[checkpoint] retained; staging output not published")
                return report
            checked_done(c,root)
            if c.execute("PRAGMA quick_check").fetchone()[0]!="ok":
                raise ValueError("Staging integrity check failed")
        guarded_paths(root,mount,output)
        if output.exists():
            raise ValueError("Staging output unexpectedly exists")
        os.replace(work,output)
        report["ready"]=True
        progress("[ready] "+str(output))
        return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--approval",required=True,type=Path)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--mount",required=True,type=Path)
    p.add_argument("--reuse",type=Path)
    p.add_argument("--ocr",action="store_true")
    p.add_argument("--lang",default="eng")
    a=p.parse_args()
    os.umask(0o077)
    report=build(m.root_path(os.environ.get("MTK_MANUAL_ROOT")),a.approval,a.output,a.mount,a.reuse,a.ocr,a.lang)
    m.emit(report)
    return 0 if report["ready"] else 1

if __name__=="__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        progress("[paused] Completed documents remain in the checkpoint; repeat the same command.")
        sys.exit(130)
    except Exception as e:
        progress(str(e))
        sys.exit(1)
