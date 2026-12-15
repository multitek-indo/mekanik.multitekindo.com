#!/usr/bin/env python3
"""Research-only adaptive range acquisition into a private quarantine.

Known operator/catalog URLs only. No login, redirects, guessed IDs, publication,
AI calls, or modifications to the production cache. Resume requires the same
strong ETag, exact Content-Range, and a verified local prefix.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import quote, urlsplit

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import bulk_download as bulk
import download_range as old_range

SAMPLES={
    "SUPUMOTOR":"https://www1.supumotor.com"+quote("/PDF-web/特种机/4、781分体步进说明书/781-f10s步进使用说明书.pdf"),
    "FENGGUANJIA":"https://www.fengguanjia.cn/upload/2023-09-18/user-manual/1631695030506950.pdf",
}
MAX_FILE=8*1024**2
START=16*1024
MIN_CHUNK=16*1024
MAX_CHUNK=64*1024
LEGACY_MAX_CHUNK=512*1024
TARGET_CHUNK_SECONDS=20
MAX_REQUESTS=8
SESSION_SECONDS=120
REQUEST_SECONDS=45


def progress(message):
    print(message,file=sys.stderr,flush=True)


def run_with_progress(args,timeout,target,length):
    started=time.monotonic()
    with subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
        try:
            while True:
                left=timeout-(time.monotonic()-started)
                if left<=0:
                    raise subprocess.TimeoutExpired(args,timeout)
                try:
                    stdout,stderr=proc.communicate(timeout=min(5,left))
                    return subprocess.CompletedProcess(args,proc.returncode,stdout,stderr)
                except subprocess.TimeoutExpired:
                    if time.monotonic()-started>=timeout:
                        raise
                    received=target.stat().st_size if target.exists() else 0
                    speed=received/max(time.monotonic()-started,0.01)
                    progress(f"  RECEIVING (unverified) {received}/{length} bytes; {speed/1024:.2f} KiB/s")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()


def robots_run(args,timeout):
    # Existing bulk robots policy is unchanged; only the research wait is bounded.
    return run(args,min(timeout,35))

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def atomic_json(path,obj):
    tmp=path.with_name(path.name+".tmp")
    with tmp.open("w",encoding="utf-8") as f:
        json.dump(obj,f,indent=2,ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,path)

def next_chunk(size,seconds,history=()):
    """Conservative controller: minimum rate across up to three good samples.

    Require two completed samples before growing, and never more than double.
    A single fast burst cannot erase the evidence of previous slow transfers.
    """
    samples=([*history,(size,seconds)])[-3:]
    rate=min(n/max(s,0.05) for n,s in samples)
    target=int(rate*TARGET_CHUNK_SECONDS)//MIN_CHUNK*MIN_CHUNK
    growth_limit=2*size if len(samples)>=2 else size
    return max(MIN_CHUNK,min(MAX_CHUNK,growth_limit,target))//MIN_CHUNK*MIN_CHUNK

def check_range(status,rc,headers,size,first,last,expected=None):
    if status in ("401","403","407","429","451"):
        raise bulk.Refusal("HTTP "+status+"; access/rate restriction")
    if status=="412":
        raise bulk.Refusal("Remote validator changed; review before new acquisition")
    if status!="206" or rc!=0:
        raise bulk.Retry("Incomplete or unsupported HTTP range; HTTP "+status[:3]+" / curl "+str(rc))
    match=old_range.RANGE.fullmatch(headers.get("content-range",""))
    tag=headers.get("etag","")
    if not match or (int(match[1]),int(match[2]))!=(first,last) or not first<=last<int(match[3]):
        raise bulk.Retry("Incorrect Content-Range")
    total=int(match[3])
    if total>MAX_FILE:
        raise bulk.Refusal("Research file size limit")
    if not old_range.ETAG.fullmatch(tag):
        raise bulk.Refusal("Strong ETag required")
    if expected and (total,tag)!=expected:
        raise bulk.Refusal("Remote object changed")
    if headers.get("content-encoding","identity").lower()!="identity" or size!=last-first+1:
        raise bulk.Retry("Encoded or incomplete range")
    return total,tag

def run(args,timeout):
    return subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,check=False)

def request(url,robot,folder,first,last,deadline,expected=None):
    host=urlsplit(url).hostname
    bulk.url(url,host)
    if bulk.auth_target(url) or not robot.can_fetch(bulk.UA,url):
        raise bulk.Refusal("Non-public or robots-restricted URL")
    delay=max(3,robot.crawl_delay(bulk.UA) or 0)
    if delay>30:
        raise bulk.Refusal("Crawl delay exceeds automatic policy")
    remaining=int(deadline-time.monotonic()-delay-3)
    if remaining<20:
        raise TimeoutError("Session time budget")
    ips=bulk.resolve_public(host)
    timeout=min(REQUEST_SECONDS,remaining)
    target=folder/"response"
    head=folder/"headers"
    for p in (target,head):
        p.unlink(missing_ok=True)
    length=last-first+1
    args=["curl","--disable","--globoff","--ipv4","--proto","=https","--noproxy","*",
          "--resolve",host+":443:"+ips[0],"--user-agent",bulk.UA,
          "--connect-timeout","15","--max-time",str(timeout),
          "--speed-time","30","--speed-limit","256","--limit-rate","250K",
          "--max-filesize",str(length),"--range",f"{first}-{last}",
          "--header","Accept-Encoding: identity","--dump-header",str(head),
          "--silent","--show-error","--output",str(target),"--write-out","%{http_code}"]
    if expected:
        args+=["--header","If-Match: "+expected[1]]
    time.sleep(delay)
    start=time.monotonic()
    progress(f"  REQUEST range={first}-{last} ({length} bytes), limit={timeout}s")
    r=run_with_progress(args+[url],timeout+3,target,length)
    seconds=time.monotonic()-start
    status=r.stdout.decode("ascii","replace").strip()
    bulk.transport_check(r,status,host)
    if status!="206" or r.returncode:
        check_range(status,r.returncode,{},0,first,last,expected)
    st=target.lstat()
    if not stat.S_ISREG(st.st_mode):
        raise bulk.Retry("Unexpected range file")
    identity=check_range(status,r.returncode,old_range.headers(head),st.st_size,first,last,expected)
    return target.read_bytes(),identity,seconds

def recover_prefix(folder,meta,identity,url):
    path=folder/"prefix.pdf.part"
    total,tag=identity
    if meta is None:
        if path.exists():
            raise ValueError("Untracked prefix; manual review required")
        return {"url":url,"total":total,"etag":tag,"accepted_bytes":0,
                "sha256":hashlib.sha256(b"").hexdigest(),"chunk":START}
    if (meta.get("url"),meta.get("total"),meta.get("etag"))!=(url,total,tag):
        raise bulk.Refusal("Saved prefix belongs to different remote object")
    accepted=meta["accepted_bytes"]
    if type(accepted) is not int or not 0<=accepted<=total:
        raise ValueError("Invalid prefix length")
    if not MIN_CHUNK<=meta["chunk"]<=LEGACY_MAX_CHUNK:
        raise ValueError("Invalid chunk size")
    if not path.exists():
        if accepted:
            raise ValueError("Saved prefix missing")
    else:
        st=path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size<accepted or st.st_size>total:
            raise ValueError("Invalid saved prefix")
        # A crash after append but before manifest commit may leave extra bytes.
        # Check the committed prefix BEFORE discarding that uncommitted suffix.
        with path.open("rb") as f:
            got=hashlib.sha256(f.read(accepted)).hexdigest()
        if got!=meta["sha256"]:
            raise ValueError("Saved prefix checksum mismatch")
        if st.st_size>accepted:
            with path.open("r+b") as f:
                f.truncate(accepted)
                f.flush()
                os.fsync(f.fileno())
    return meta

def append_piece(folder,meta,data):
    path=folder/"prefix.pdf.part"
    if meta["accepted_bytes"]==0 and not data.startswith(b"%PDF-"):
        raise bulk.Refusal("First range does not begin with PDF header")
    with path.open("ab") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    meta["accepted_bytes"]+=len(data)
    meta["sha256"]=digest(path)
    atomic_json(folder/"manifest.json",meta)

def transfer(vendor,root):
    url=SAMPLES[vendor]
    host=urlsplit(url).hostname
    report={"vendor":vendor,"url":url,"status":"INCOMPLETE",
            "verified_pdf_count":None,"production_changes":False,
            "authorized_for_publication":False,"requests":[]}
    start=time.monotonic()
    folder=root/vendor
    folder.mkdir(mode=0o700,exist_ok=True)
    if not stat.S_ISDIR(folder.lstat().st_mode) or folder.lstat().st_uid!=os.getuid() or folder.lstat().st_mode&0o077:
        raise ValueError("Unsafe quarantine")
    manifest=folder/"manifest.json"
    meta=None
    phase="PREREQUISITE"
    try:
        if not shutil.which("qpdf"):
            raise ValueError("qpdf unavailable; no transfer started")
        with tempfile.TemporaryDirectory(prefix="mtk-range-") as tmp:
            scratch=Path(tmp)
            phase="ROBOTS"
            progress(f"[{vendor}] ROBOTS CHECK (bounded 35s subprocess)")
            robot=bulk.robots({"host":host},scratch,robots_run)
            deadline=start+SESSION_SECONDS
            phase="RANGE_PROBE"
            progress(f"[{vendor}] RANGE PROBE")
            _,identity,sec=request(url,robot,scratch,0,0,deadline)
            report["requests"].append({"range":"0-0","bytes":1,"seconds":round(sec,3)})
            phase="RESUME_VALIDATION"
            meta=recover_prefix(folder,json.loads(manifest.read_text()) if manifest.exists() else None,identity,url)
            # Conservative first piece on restart; old manifests remain compatible.
            meta["chunk"]=min(meta["chunk"],START)
            atomic_json(manifest,meta)
            report["resumed_bytes"]=meta["accepted_bytes"]
            report["total_bytes"]=meta["total"]
            progress(f"[{vendor}] VERIFIED RESUME {meta['accepted_bytes']}/{meta['total']} bytes")
            phase="TRANSFER"
            history=[]
            for _ in range(MAX_REQUESTS-1):
                first=meta["accepted_bytes"]
                if first==meta["total"] or time.monotonic()+25>=deadline:
                    break
                last=min(first+meta["chunk"],meta["total"])-1
                data,_,sec=request(url,robot,scratch,first,last,deadline,identity)
                meta["chunk"]=next_chunk(len(data),sec,history)
                history.append((len(data),sec))
                history=history[-2:]
                append_piece(folder,meta,data)
                accepted,total=meta["accepted_bytes"],meta["total"]
                speed=len(data)/max(sec,0.05)
                progress(f"[{vendor}] VERIFIED {accepted}/{total} bytes ({100*accepted/total:.2f}%) | last chunk {speed/1024:.2f} KiB/s | next {meta['chunk']//1024} KiB | estimated remaining transfer {(total-accepted)/speed:.0f}s (excludes overhead)")
                report["requests"].append({"range":f"{first}-{last}","bytes":len(data),
                                           "seconds":round(sec,3),"next_chunk":meta["chunk"]})
        if meta["accepted_bytes"]==meta["total"]:
            path=folder/"prefix.pdf.part"
            phase="PDF_CHECK"
            progress(f"[{vendor}] PDF STRUCTURE CHECK")
            check=run(["qpdf","--check",str(path)],45)
            report["qpdf_exit"]=check.returncode
            if check.returncode==0:
                report.update(status="PDF_STRUCTURAL_PASS",verified_pdf_count=1,
                              sha256=digest(path),quarantine_file=str(path))
            else:
                report["status"]="PDF_CHECK_FAILED"
        else:
            report["status"]="VERIFIED_PREFIX_SAVED"
    except (bulk.Refusal,bulk.Retry,ValueError,OSError,subprocess.TimeoutExpired) as exc:
        report.update(status="STOPPED",error_type=type(exc).__name__,failed_phase=phase)
        if isinstance(exc,subprocess.TimeoutExpired):
            report["reason"]="Bounded subprocess timeout"
        progress(f"[{vendor}] STOPPED phase={phase} error={type(exc).__name__}")
        if isinstance(exc,(bulk.Refusal,bulk.Retry)):
            report["reason"]=str(exc)[:200]
        if isinstance(exc,ValueError) and not isinstance(exc,(bulk.Refusal,bulk.Retry)):
            report["reason"]="Local verification or prerequisite failed"
    if meta:
        report.update(accepted_bytes=meta["accepted_bytes"],total_bytes=meta["total"])
    report["elapsed_seconds"]=round(time.monotonic()-start,3)
    atomic_json(folder/"last-report.json",report)
    return report

class SelfTest(unittest.TestCase):
    def test_progress_runner(self):
        with tempfile.TemporaryDirectory() as t:
            result=run_with_progress([sys.executable,"-c","print(123)"],5,Path(t)/"response",1)
            self.assertEqual(result.returncode,0)
            self.assertEqual(result.stdout.strip(),b"123")
    def test_range(self):
        self.assertEqual(check_range("206",0,{"etag":'"abc"',"content-range":"bytes 0-9/100"},10,0,9),(100,'"abc"'))
    def test_refuse_access(self):
        for status in ("403","429","412"):
            with self.assertRaises(bulk.Refusal):
                check_range(status,0,{},0,0,9)
    def test_wrong_validator(self):
        with self.assertRaises(bulk.Refusal):
            check_range("206",0,{"etag":'"new"',"content-range":"bytes 0-9/100"},10,0,9,(100,'"old"'))
    def test_partial_range(self):
        with self.assertRaises(bulk.Retry):
            check_range("206",56,{},4,0,9)
    def test_adaptive_bounds(self):
        self.assertEqual(next_chunk(65536,60),MIN_CHUNK)
        self.assertEqual(next_chunk(65536,10000),MIN_CHUNK)
        self.assertEqual(next_chunk(65536,0.01),MAX_CHUNK)
    def test_single_fast_sample_does_not_grow(self):
        self.assertEqual(next_chunk(16384,1.538),16384)
    def test_observed_slow_slow_fast_sequence(self):
        self.assertEqual(next_chunk(16384,1.538,[(16384,24.147),(16384,22.589)]),16384)
    def test_sustained_growth_is_bounded(self):
        self.assertEqual(next_chunk(16384,1,[(16384,1)]),32768)
        self.assertEqual(next_chunk(32768,1,[(16384,1)]),65536)
        self.assertEqual(next_chunk(65536,1,[(32768,1)]),65536)
    def test_legacy_manifest_chunk_is_accepted(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)
            meta=recover_prefix(p,None,(100,'"a"'),"https://example.org/a.pdf")
            meta["chunk"]=311296
            self.assertEqual(recover_prefix(p,meta,(100,'"a"'),meta["url"])["chunk"],311296)
    def test_resume_checksum_and_crash_suffix(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)
            meta=recover_prefix(p,None,(100,'"a"'),"https://example.org/a.pdf")
            append_piece(p,meta,b"%PDF-1.7")
            with (p/"prefix.pdf.part").open("ab") as f:
                f.write(b"uncommitted")
            self.assertEqual(recover_prefix(p,meta,(100,'"a"'),meta["url"])["accepted_bytes"],8)
            self.assertEqual((p/"prefix.pdf.part").read_bytes(),b"%PDF-1.7")
            (p/"prefix.pdf.part").write_bytes(b"badxxxxx")
            with self.assertRaises(ValueError):
                recover_prefix(p,meta,(100,'"a"'),meta["url"])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--live",action="store_true")
    p.add_argument("--vendor",choices=tuple(SAMPLES))
    a=p.parse_args()
    if a.self_test:
        unittest.main(argv=["adaptive_range_pilot"],verbosity=2)
    elif a.live and a.vendor:
        state=os.environ.get("STATE_DIRECTORY")
        if not state or os.getuid()==0:
            p.error("live requires an unprivileged isolated systemd StateDirectory")
        print(json.dumps(transfer(a.vendor,Path(state)),ensure_ascii=False,indent=2),flush=True)
    else:
        p.error("use --self-test or --live --vendor")
if __name__=="__main__":
    main()
