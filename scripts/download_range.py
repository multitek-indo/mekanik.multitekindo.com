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
    for entry in (path,cache_path(p,j,"adaptive-v1:"+value)[1],cache_path(p,j,"complete-v1:"+value)[1]):
        if entry.exists():
            private_dir(entry)
            shutil.rmtree(entry)

def prune(p):
    root=p.VAULT/"bulk-transfer-cache"
    if not root.exists():return
    private_dir(root)
    jobs=p.STATE.get("bulk_jobs",{})
    for folder in root.iterdir():
        # Interrupted complete-cache writes have not been published. Only the
        # single locked pipeline worker calls prune.
        if re.fullmatch(r"\.complete-[0-9a-f]{32}-[a-z0-9_]{8}",folder.name):
            private_dir(folder);shutil.rmtree(folder);continue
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
        self.request_timeout=100;self.min_speed=1024;self.deadline=None

    def request(self,first,last,validator=None):
        if not self.robot.can_fetch(bulk.UA,self.url):raise bulk.Refusal("robots.txt disallows request")
        if last-first+1>CHUNK:raise ValueError("Range chunk too large")
        length=last-first+1
        if self.j["bytes"]+length>bulk.MAX_BYTES:raise bulk.Retry("Transfer byte budget")
        host=self.j["host"]
        ips=bulk.resolve_public(host)
        target=self.folder/"range-response";head=self.folder/"range-headers"
        for f in (target,head):f.unlink(missing_ok=True)
        delay=self.robot.crawl_delay(bulk.UA) or 0
        if delay>30:raise bulk.Refusal("Crawl delay exceeds automatic policy")
        delay=max(3,delay)
        timeout=self.request_timeout
        if self.deadline is not None:
            timeout=min(timeout,int(self.deadline-time.monotonic()-delay-3))
            if timeout<20:raise bulk.AdaptivePending("Range session budget reached")
        time.sleep(delay)
        args=["curl","--disable","--globoff","--ipv4","--proto","=https","--noproxy","*","--resolve",host+":443:"+ips[0],
              "--user-agent",bulk.UA,"--connect-timeout","15","--max-time",str(timeout),"--speed-time","30","--speed-limit",str(self.min_speed),
              "--limit-rate","250K","--max-filesize",str(length),"--range",f"{first}-{last}","--header","Accept-Encoding: identity",
              "--dump-header",str(head),"--silent","--show-error","--output",str(target),"--write-out","%{http_code}\n%{content_type}"]
        if validator:args.extend(["--header","If-Match: "+validator])
        r=self.run(args+[self.url],timeout+10)
        status,_,ctype=r.stdout.decode("ascii","replace").partition("\n")
        if status in ("401","403","407","429","451"):raise bulk.Refusal("HTTP "+status+"; access/rate restriction")
        if status.startswith("3"):raise bulk.Refusal("Redirect requires explicit final public URL")
        if status in ("404","410"):raise bulk.NotFound("HTTP "+status)
        bulk.transport_check(r,status,host)
        if target.exists():
            st=target.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_size>length:raise bulk.Retry("Unsafe range response")
            self.j["bytes"]+=st.st_size
            self.p.save()
        if not validator and status in ("200","416"):return None
        if status=="412":raise bulk.Retry("Remote object validator changed")
        if self.deadline is not None and status=="206" and r.returncode in (18,28,55,56):
            raise bulk.TransportRetry("TIMEOUT" if r.returncode==28 else "NETWORK",host,
                "Incomplete remote range (curl "+str(r.returncode)+"); verified prefix retained",
                "Recheck vendor connectivity; resume the same verified object.")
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


# V6.8.0: bounded native range fallback. Keep aria2's legacy cache/layout
# separate so an upgrade or rollback never reinterprets old chunk manifests.
ADAPTIVE_MIN=16*1024
ADAPTIVE_MAX=64*1024
ADAPTIVE_SESSION=120
ADAPTIVE_REQUESTS=8

def adaptive_size(size,seconds,history=()):
    samples=([*history,(size,seconds)])[-3:]
    rate=min(n/max(s,0.05) for n,s in samples)
    target=int(rate*20)//ADAPTIVE_MIN*ADAPTIVE_MIN
    cap=size*2 if len(samples)>=2 else size
    return max(ADAPTIVE_MIN,min(ADAPTIVE_MAX,cap,target))//ADAPTIVE_MIN*ADAPTIVE_MIN

def private_file(path):
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o077:
        raise ValueError("Unsafe adaptive cache file")
    return st

class AdaptiveTransfer(Transfer):
    """One bounded scheduler slice, with SHA-checked durable prefix."""
    def __init__(self,p,j,value,folder,run,robot):
        super().__init__(p,j,value,folder,run,robot)
        self.root,self.cache=cache_path(p,j,"adaptive-v1:"+self.url)
        self.request_timeout=45;self.min_speed=256
        self.deadline=time.monotonic()+ADAPTIVE_SESSION
        self.accepted=0;self.sha=hashlib.sha256()
        self.prefix=self.cache/"prefix.part"
        self.manifest=self.cache/"adaptive.json"

    def identity(self):
        return {"schema":1,"url":self.url,"total":self.total,"etag":self.etag}

    def checkpoint(self):
        self.p.atomic(self.manifest,{"meta":self.identity(),"accepted":self.accepted,
                                     "sha256":self.sha.hexdigest()})

    def restore(self):
        private_dir(self.root);private_dir(self.cache)
        if self.manifest.is_symlink():raise bulk.Refusal("Unsafe adaptive checkpoint")
        if not self.manifest.exists():
            if self.prefix.exists() or self.prefix.is_symlink():
                raise bulk.Refusal("Untracked adaptive prefix; operator review required")
            self.checkpoint();return
        private_file(self.manifest)
        row=self.p.read(self.manifest,{})
        if not isinstance(row,dict) or row.get("meta")!=self.identity():
            raise bulk.Refusal("Remote identity changed; retained prefix requires review")
        n=row.get("accepted")
        if type(n) is not int or not 0<=n<=self.total:
            raise bulk.Refusal("Invalid adaptive checkpoint length")
        if not self.prefix.exists():
            if n or self.prefix.is_symlink():raise bulk.Refusal("Adaptive prefix missing")
        else:
            st=private_file(self.prefix)
            if not n<=st.st_size<=self.total:raise bulk.Refusal("Adaptive prefix length mismatch")
            with self.prefix.open("rb") as f:
                remaining=n
                while remaining:
                    block=f.read(min(remaining,1024*1024))
                    if not block:raise bulk.Refusal("Adaptive prefix shortened")
                    self.sha.update(block);remaining-=len(block)
            if self.sha.hexdigest()!=row.get("sha256"):
                raise bulk.Refusal("Adaptive prefix checksum mismatch")
            if st.st_size>n:
                # Recover only an uncommitted crash suffix after verifying committed bytes.
                with self.prefix.open("r+b") as f:
                    f.truncate(n);f.flush();os.fsync(f.fileno())
        if self.sha.hexdigest()!=row.get("sha256"):
            raise bulk.Refusal("Adaptive checkpoint checksum mismatch")
        self.accepted=n

    def append(self,source,length):
        # Copy from unprivileged scratch into a private stable file first.
        staged=self.cache/"piece.tmp"
        staged.unlink(missing_ok=True)
        try:
            self.p.copy_checked(source,staged);staged.chmod(0o600)
            data=staged.read_bytes()
            if len(data)!=length or self.accepted+length>self.total:
                raise bulk.Refusal("Adaptive piece length mismatch")
            if self.accepted==0 and not data.startswith(b"%PDF-"):
                raise bulk.Refusal("Range source does not start with PDF header")
            fd=os.open(self.prefix,os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,"ab") as f:
                st=os.fstat(f.fileno())
                if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o077 or st.st_size!=self.accepted:
                    raise bulk.Refusal("Unsafe adaptive prefix append")
                f.write(data);f.flush();os.fsync(f.fileno())
            self.sha.update(data);self.accepted+=length
            self.checkpoint()
        finally:staged.unlink(missing_ok=True)

    def progress(self,speed=None):
        row={"url":self.url,"verified_bytes":self.accepted,"total_bytes":self.total,
             "updated":time.time()}
        if speed is not None and speed>0:
            row["speed_kib_s"]=round(speed/1024,2)
            row["eta_seconds"]=round((self.total-self.accepted)/speed)
        self.j["transfer_progress"]=row
        self.p.save()

    def acquire(self,import_file):
        # Never invoke another transport around an access/validator refusal.
        start=None
        try:
            probe=self.request(0,0)
            if not probe:
                if self.manifest.exists() or self.prefix.exists():
                    raise bulk.Refusal("Existing adaptive prefix cannot be revalidated")
                return None
            _,self.total,self.etag,self.ctype=probe
            self.restore();self.progress()
            start=self.accepted;history=[];chunk=ADAPTIVE_MIN
            for _ in range(ADAPTIVE_REQUESTS-1):
                if self.accepted==self.total or time.monotonic()+25>=self.deadline:break
                first=self.accepted;last=min(self.total,first+chunk)-1
                began=time.monotonic()
                source,_,_,_=self.request(first,last,self.etag)
                seconds=time.monotonic()-began
                self.append(source,last-first+1)
                self.progress((last-first+1)/max(seconds,0.05))
                chunk=adaptive_size(last-first+1,seconds,history)
                history=([*history,(last-first+1,seconds)])[-2:]
            if self.accepted==self.total:
                dest,sha=import_file(self.prefix,self.sha.hexdigest())
                if sha!=self.sha.hexdigest() or dest.stat().st_size!=self.total:
                    raise bulk.Refusal("Adaptive assembled PDF checksum mismatch")
                return {"path":dest,"type":self.ctype}
            if self.accepted>start:
                raise bulk.AdaptivePending("Verified PDF prefix saved; next bounded slice queued")
            raise bulk.TransportRetry("TIMEOUT",self.j["host"],"Adaptive slice made no progress",
                                      "Check vendor connectivity; verified prefix retained.")
        except bulk.AdaptivePending:
            if start is not None and self.accepted>start:
                raise
            raise bulk.TransportRetry("TIMEOUT",self.j["host"],"Adaptive slice made no progress",
                                      "Check vendor connectivity; verified prefix retained.")
        except bulk.TransportRetry:
            raise
        except bulk.Retry as exc:
            # A validation failure is not permission to discard a valid prefix
            # or try a different transport against the same object.
            raise bulk.Refusal("Adaptive range validation failed; retained cache requires review: "+str(exc)[:120]) from exc
