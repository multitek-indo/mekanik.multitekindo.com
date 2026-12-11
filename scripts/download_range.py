"""Verified remote byte-range cache for aria2 relay.
Only public same-host HTTPS; strong ETag and exact Content-Range are mandatory.
No unvalidated partial file is ever published."""
import hashlib
import ipaddress
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import time
import bulk_download as bulk

CHUNK=4*1024**2
ETAG=re.compile(r'"[\x21\x23-\x7e]{1,128}"\Z')
RANGE=re.compile(r"bytes (\d+)-(\d+)/(\d+)\Z")

def private_dir(path):
    if not path.exists():
        path.mkdir(mode=0o700)
    s=path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077:
        raise ValueError("Unsafe range cache directory")

def cache_path(p,j,value):
    if not bulk.JOB.fullmatch(j["id"]):raise ValueError("Invalid cache ID")
    root=p.VAULT/"bulk-transfer-cache"
    return root,root/(j["id"]+"-"+hashlib.sha256(value.encode()).hexdigest())

def clear(p,j,value):
    root,path=cache_path(p,j,value)
    if not root.exists():return
    private_dir(root)
    if path.exists():
        private_dir(path)
        shutil.rmtree(path)

def prune(p):
    root=p.VAULT/"bulk-transfer-cache"
    if not root.exists():return
    private_dir(root)
    jobs=p.STATE.get("bulk_jobs",{})
    for folder in root.iterdir():
        if not re.fullmatch(r"[0-9a-f]{32}-[0-9a-f]{64}",folder.name):continue
        job=jobs.get(folder.name[:32])
        if not job or job["status"] in bulk.TERMINAL:
            private_dir(folder);shutil.rmtree(folder)

def headers(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size>65536:raise bulk.Retry("Unsafe remote headers")
        raw=f.read(65537)
    if len(raw)>65536:raise bulk.Retry("Remote headers too large")
    sections=re.split(br"\r?\n\r?\n",raw)
    result={}
    for block in sections:
        if not block.startswith(b"HTTP/"):continue
        result={}
        for line in block.splitlines()[1:]:
            key,sep,val=line.partition(b":")
            if sep:result[key.decode("ascii","replace").lower()]=val.strip().decode("latin-1")
    return result

class Transfer:
    def __init__(self,p,j,value,folder,run,robot):
        self.p=p;self.j=j;self.url=bulk.url(value,j["host"]);self.folder=folder
        self.run=run;self.robot=robot;self.total=0;self.etag=None;self.ctype="application/pdf";self.parts={}
        self.root,self.cache=cache_path(p,j,self.url)

    def request(self,first,last,validator=None):
        if not self.robot.can_fetch(bulk.UA,self.url):raise bulk.Refusal("robots.txt disallows request")
        if last-first+1>CHUNK:raise ValueError("Range chunk too large")
        length=last-first+1
        if self.j["bytes"]+length>bulk.MAX_BYTES:raise bulk.Retry("Transfer byte budget")
        host=self.j["host"]
        ips=sorted({a[4][0] for a in socket.getaddrinfo(host,443,socket.AF_INET,socket.SOCK_STREAM)})
        if not ips or not all(ipaddress.ip_address(ip).is_global for ip in ips):raise bulk.Refusal("Non-public DNS address; stopped")
        target=self.folder/"range-response";head=self.folder/"range-headers"
        for f in (target,head):f.unlink(missing_ok=True)
        delay=self.robot.crawl_delay(bulk.UA) or 0
        if delay>30:raise bulk.Refusal("Crawl delay exceeds automatic policy")
        time.sleep(max(3,delay))
        args=["curl","--disable","--globoff","--ipv4","--proto","=https","--noproxy","*","--resolve",host+":443:"+ips[0],
              "--user-agent",bulk.UA,"--connect-timeout","15","--max-time","100","--speed-time","30","--speed-limit","1024",
              "--limit-rate","250K","--max-filesize",str(length),"--range",f"{first}-{last}","--header","Accept-Encoding: identity",
              "--dump-header",str(head),"--silent","--show-error","--output",str(target),"--write-out","%{http_code}\n%{content_type}"]
        if validator:args.extend(["--header","If-Match: "+validator])
        r=self.run(args+[self.url],110)
        status,_,ctype=r.stdout.decode("ascii","replace").partition("\n")
        if status in ("401","403","407","429","451"):raise bulk.Refusal("HTTP "+status+"; access/rate restriction")
        if status.startswith("3"):raise bulk.Refusal("Redirect requires explicit final public URL")
        if status in ("404","410"):raise bulk.NotFound("HTTP "+status)
        if target.exists():
            st=target.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_size>length:raise bulk.Retry("Unsafe range response")
            self.j["bytes"]+=st.st_size
            self.p.save()
        if not validator and status in ("200","416"):return None
        if status=="412":raise bulk.Retry("Remote object validator changed")
        if r.returncode or status!="206" or not target.is_file() or target.stat().st_size!=length:
            raise bulk.Retry("Range response incomplete")
        h=headers(head);match=RANGE.fullmatch(h.get("content-range",""));etag=h.get("etag","")
        if not match or (int(match[1]),int(match[2]))!=(first,last) or not first<=last<int(match[3]):
            raise bulk.Retry("Incorrect Content-Range")
        total=int(match[3])
        if total>bulk.FILE_BYTES:raise ValueError("Remote PDF exceeds file limit")
        if not ETAG.fullmatch(etag):
            if validator:raise bulk.Retry("Strong ETag disappeared")
            return None
        if validator and (etag!=validator or total!=self.total):raise bulk.Retry("Remote object changed")
        if h.get("content-encoding","identity").lower()!="identity":raise bulk.Retry("Encoded byte range refused")
        return target,total,etag,ctype.lower().split(";",1)[0]

    def probe(self):
        result=self.request(0,0)
        if not result:return False
        _,self.total,self.etag,self.ctype=result
        private_dir(self.root);private_dir(self.cache)
        metadata={"url":self.url,"total":self.total,"etag":self.etag,"chunk":CHUNK}
        saved=self.p.read(self.cache/"manifest.json",{})
        if saved.get("meta")!=metadata:
            # Cache contains only our own verified chunks, never production files.
            for f in self.cache.iterdir():
                if f.name=="manifest.json" or re.fullmatch(r"\d+\.part",f.name):
                    if not stat.S_ISREG(f.lstat().st_mode):raise ValueError("Unexpected cache entry")
                    f.unlink()
                else:raise ValueError("Unexpected cache entry")
            saved={"meta":metadata,"parts":{}}
            self.p.atomic(self.cache/"manifest.json",saved)
        self.parts=saved.get("parts",{})
        return True

    def piece(self,start):
        last=min(self.total-1,start+CHUNK-1);length=last-start+1
        path=self.cache/(str(start)+".part");sha=self.parts.get(str(start))
        if path.exists():
            st=path.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o077:raise ValueError("Unsafe cache part")
            if sha and st.st_size==length and self.p.health.digest(path)==sha:return path
            path.unlink()
        result=self.request(start,last,self.etag)
        source=result[0]
        sha=self.p.copy_checked(source,path)
        path.chmod(0o600)
        self.parts[str(start)]=sha
        self.p.atomic(self.cache/"manifest.json",{"meta":{"url":self.url,"total":self.total,"etag":self.etag,"chunk":CHUNK},"parts":self.parts})
        return path

    def stream(self,conn,start,length):
        end=start+length
        while start<end:
            chunk_start=(start//CHUNK)*CHUNK
            path=self.piece(chunk_start)
            offset=start-chunk_start;count=min(end-start,path.stat().st_size-offset)
            with path.open("rb") as f:
                f.seek(offset)
                left=count
                while left:
                    block=f.read(min(left,1024*1024))
                    if not block:raise OSError("Short verified range")
                    conn.sendall(block);left-=len(block)
            start+=count

    def verify(self,path):
        if path.stat().st_size!=self.total:raise ValueError("aria2 output length mismatch")
        with path.open("rb") as f:
            for start in range(0,self.total,CHUNK):
                length=min(CHUNK,self.total-start)
                block=f.read(length)
                if len(block)!=length or hashlib.sha256(block).hexdigest()!=self.parts.get(str(start)):
                    raise ValueError("aria2 output range SHA mismatch")
