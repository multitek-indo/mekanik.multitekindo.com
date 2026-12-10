#!/usr/bin/env python3
"""Reuse the existing JACK catalog API. Never write to indexed sources."""
import argparse
import collections
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://kb.chinajack.com/base/jkApi/V1"
PACK = "2034566581987500033"
MOUNT = Path("/home/office.multititekindo.com")
ROOT = MOUNT / "port3/MANUAL BOOK/JACK"
BASE = MOUNT / "httrack-recovery/JACK-api"
HEADERS = {"User-Agent": "Multitek-Manual-Recovery/1.0", "Accept-Language": "en"}

def safe_name(name):
    name = re.sub(r'[\\/:*?"<>|]+', "-", str(name)).strip()
    if not name or name in (".", "..") or any(ord(c)<32 for c in name):
        raise ValueError("Invalid catalog filename")
    return name

def normalize_url(url):
    p = urllib.parse.urlsplit(urllib.parse.urljoin(API + "/", url))
    host = p.hostname or ""
    if p.scheme != "https" or p.username or p.password or p.port not in (None,443) or not (host == "chinajack.com" or host.endswith(".chinajack.com")):
        raise ValueError("Unapproved source host or protocol: " + host)
    # Preserve valid percent escapes and literal plus; encode Unicode/spaces.
    enc = lambda s, safe: urllib.parse.quote(re.sub(r"%(?![0-9a-fA-F]{2})","%25",s), safe=safe+"%")
    return urllib.parse.urlunsplit((p.scheme,p.netloc,enc(p.path,"/+:@!$&'()*;,=-._~"),enc(p.query,"=&+/:?@!$'()*;,.-_~"),""))

class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req,fp,code,msg,headers,normalize_url(urllib.parse.urljoin(req.full_url,newurl)))

OPENER = urllib.request.build_opener(SafeRedirect())

class StopRun(Exception):
    pass

def retry(action):
    for attempt in range(3):
        try:
            return action()
        except urllib.error.HTTPError as e:
            if e.code in (401,403,429):
                raise StopRun("Source access denied or rate limited: HTTP "+str(e.code)) from e
            if e.code not in (408,500,502,503,504,560) or attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if attempt == 2:
                raise
        time.sleep(15*(attempt+1))

def post(endpoint,payload=None):
    def call():
        data = b"" if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(normalize_url(API+"/"+endpoint),data=data,headers={**HEADERS,"Content-Type":"application/json"},method="POST")
        with OPENER.open(req,timeout=45) as r:
            raw=r.read(8*1024*1024+1)
            if len(raw)>8*1024*1024:
                raise ValueError("Catalog response too large")
            return json.loads(raw.decode("utf-8"))
    value=retry(call)
    time.sleep(.5)
    return value

def fetch_models(code):
    items=[]
    for page in range(1,1001):
        body=post("modelSearch",{"pageNum":page,"pageSize":12,"parentId":"","typeCode":code,"categoryId":"","categoryName":"","toolsPackId":PACK}).get("body")
        if not isinstance(body,dict):
            return None
        items.extend(body.get("records") or [])
        if page>=int(body.get("pages") or 1):
            return items
    raise ValueError("Catalog page limit reached")

def validate(path):
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size<32:
            return False
        with path.open("rb") as f:
            if b"%PDF-" not in f.read(1024):
                return False
            f.seek(max(0,path.stat().st_size-65536))
            if b"%%EOF" not in f.read():
                return False
        r=subprocess.run(["pdfinfo",str(path)],capture_output=True,text=True,errors="replace",timeout=45,env={**os.environ,"LC_ALL":"C"})
        return r.returncode==0 and bool(re.search(r"^Pages:\s+[1-9]\d*",r.stdout,re.M)) and not re.search(r"Illegal character|Command token too long|Couldn't (?:read xref|find trailer)",r.stderr,re.I)
    except (OSError,subprocess.SubprocessError):
        return False

def download(url,dest):
    part=dest.with_name(dest.name+".part")
    def call():
        dest.parent.mkdir(parents=True,exist_ok=True)
        part.unlink(missing_ok=True)
        start=time.monotonic()
        with OPENER.open(urllib.request.Request(url,headers=HEADERS),timeout=90) as resp, part.open("xb") as out:
            if resp.status!=200:
                raise ValueError("Unexpected HTTP status")
            length=resp.headers.get("Content-Length")
            total=0
            while True:
                chunk=resp.read(65536)
                if not chunk:
                    break
                total+=len(chunk)
                if total>512*1024*1024 or time.monotonic()-start>1800:
                    raise ValueError("PDF size/time limit")
                out.write(chunk)
                time.sleep(max(0,total/(512*1024)-(time.monotonic()-start)))
            if length and length.isdigit() and total!=int(length):
                raise OSError("Incomplete response")
            out.flush()
            os.fsync(out.fileno())
        if not validate(part):
            raise ValueError("Downloaded PDF failed validation")
        os.replace(part,dest)
    try:
        retry(call)
    finally:
        part.unlink(missing_ok=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan-only",action="store_true",help="Discover catalog and compare local files without downloading PDFs")
    args=p.parse_args()
    os.umask(0o077)
    if not MOUNT.is_mount() or not ROOT.is_dir() or not shutil.which("pdfinfo"):
        raise SystemExit("Storage or pdfinfo unavailable")
    base=BASE.resolve()
    if base.is_relative_to(ROOT.parent.resolve()) or not base.is_relative_to(MOUNT.resolve()):
        raise SystemExit("Unsafe recovery path")
    base.mkdir(parents=True,exist_ok=True)
    import fcntl
    with (base/".recovery.lock").open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Recovery already running")
        return run(base,args)

def run(base,args):
    counts=collections.Counter()
    seen={}
    with (base/"recovery-results.jsonl").open("a",encoding="utf-8") as log:
        def record(status,rel="",detail=""):
            counts[status]+=1
            print(status,rel,detail,flush=True)
            log.write(json.dumps({"status":status,"path":rel,"detail":detail},ensure_ascii=False)+"\n")
            log.flush()
        try:
            rows=fetch_models("")
            if rows is None:
                rows=[]
                for tc in ("type1","type2","type3","type5"):
                    part=fetch_models(tc)
                    if part is None:
                        record("catalog_error",tc,"Model list unavailable")
                    else:
                        rows.extend(part)
            models={str(x["value"]):x for x in rows}
            if not models:
                raise ValueError("No models returned")
            print("Models:",len(models),flush=True)
            for idx,(cid,m) in enumerate(models.items(),1):
                cat=safe_name(m["name"])
                print(f"[{idx}/{len(models)}] {cat}",flush=True)
                try:
                    body=post("getJkKnowledgeCategoryInfo/"+urllib.parse.quote(cid,safe="")).get("body")
                    if not isinstance(body,dict):
                        raise ValueError("Invalid model body")
                    types=body.get("typeCodes") or []
                except StopRun:
                    raise
                except Exception as e:
                    record("catalog_error",cat,str(e)[:500]);continue
                for tc in types:
                    label=safe_name(tc["label"])
                    try:
                        docs=post("getJkKnowledgeInfoTransVO/"+urllib.parse.quote(cid,safe="")+"/"+urllib.parse.quote(str(tc["id"]),safe="")).get("body")
                        if not isinstance(docs,list):
                            raise ValueError("Invalid document list")
                    except StopRun:
                        raise
                    except Exception as e:
                        record("catalog_error",cat+"/"+label,str(e)[:500]);continue
                    for doc in docs:
                        raw=doc.get("filePath") or doc.get("fileConvertPath") or ""
                        if (doc.get("fileSuffix") or "").lower().lstrip(".")!="pdf" and not urllib.parse.urlsplit(raw).path.lower().endswith(".pdf"):
                            continue
                        rel=""
                        try:
                            fname=safe_name(doc.get("fileName") or os.path.basename(raw.split("?")[0]))
                            if not fname.lower().endswith(".pdf"):
                                fname+=".pdf"
                            rel=str(Path(cat)/label/fname)
                            if not raw:
                                raise ValueError("Missing download URL")
                            url=normalize_url(raw)
                            if rel in seen:
                                if seen[rel]!=url:
                                    record("collision",rel,"Different URL for same local name")
                                continue
                            seen[rel]=url
                            src=(ROOT/rel).resolve()
                            dest=(base/"files"/rel).resolve()
                            if not src.is_relative_to(ROOT.resolve()) or not dest.is_relative_to(base/"files"):
                                raise ValueError("Path escapes root")
                            if validate(src):
                                record("existing_valid",rel);continue
                            if validate(dest):
                                record("recovery_valid",rel);continue
                            if args.plan_only:
                                record("needs_download",rel);continue
                            download(url,dest)
                            record("downloaded",rel)
                        except StopRun:
                            raise
                        except Exception as e:
                            record("failed",rel,str(e)[:500])
                        time.sleep(1)
        except StopRun as e:
            record("stopped","",str(e))
        except Exception as e:
            record("catalog_error","",str(e)[:500])
    summary=dict(counts)
    (base/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("SUMMARY",json.dumps(summary,ensure_ascii=False),flush=True)
    print("Original PDFs and production index unchanged.")
    return 1 if any(counts[k] for k in ("failed","catalog_error","collision","stopped")) else 0

if __name__=="__main__":
    raise SystemExit(main())
