"""Root-owned constrained relay for optional external download adapters.
Only the broker performs public HTTPS requests, via the existing curl policy.
The separate unprivileged unit has PrivateNetwork and a restricted filesystem.
"""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import socket
import stat
import struct
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
import bulk_download as bulk
import download_range as ranges

TOOLS=("httrack","wget","scrapy","playwright","aria2")
DISCOVERY=TOOLS[:-1]
RUNTIME=Path("/run/multitek-document-adapters")
LIB=Path("/usr/local/libexec/multitek-document-pipeline")
VENV=Path("/opt/multitek-download-adapters/bin/python")
MAX_REQUESTS=16
DISCOVERY_BYTES=24*1024**2

class AdapterError(ValueError):pass

def discovery_status(returncode,failure,links):
    """A clean child exit is insufficient when the broker observed errors."""
    if returncode==0 and not failure:return "complete"
    return "partial" if links else "failed"

def installed(tool):
    if tool in ("scrapy","playwright"):
        return VENV.is_file()
    return Path("/usr/bin/"+("aria2c" if tool=="aria2" else tool)).is_file()

def read_regular(path,limit,uid=None):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or not 0<=st.st_size<=limit or (uid is not None and st.st_uid!=uid):
            raise AdapterError("Unexpected adapter output")
        data=f.read(limit+1)
        if len(data)!=st.st_size:raise AdapterError("Adapter output changed")
        return data

def range_slice(value,size):
    if not value:return 0,size-1,200
    match=re.fullmatch(r"bytes=(\d+)-(\d*)",value)
    if not match:raise ValueError("Unsupported Range")
    first=int(match[1]);last=min(size-1,int(match[2])) if match[2] else size-1
    if not 0<=first<=last<size:raise ValueError("Invalid Range")
    return first,last,206

class Relay:
    def __init__(self,p,j,tool,folder,run,robot,seed):
        self.p=p;self.j=j;self.tool=tool;self.folder=folder;self.run=run;self.robot=robot
        self.seed=bulk.url(seed,j["host"]);self.cache={};self.links=set();self.requests=0;self.spent=0;self.blocked=None
        self.transport_error=None;self.transfer=None;self.probed=False;self.diagnostics={"html":0,"json":0,"pdf":0,"unsupported":0,"redirect":0,"not_found":0,"rejected":0}
        self.deadline=time.monotonic()+(1550 if tool=="aria2" else 200)

    def collect(self,links):
        for link,kind,*_ in links:
            if kind!="direct" or len(self.links)>=bulk.MAX_QUEUE:continue
            try:
                v=bulk.item_url(link,self.j["host"],kind)
                if bulk.auth_target(v):continue
                if urlsplit(v).hostname!=self.j["host"] or self.robot.can_fetch(bulk.UA,v):self.links.add(v)
            except (ValueError,TypeError):self.diagnostics["rejected"]+=1

    def response(self,req):
        if not isinstance(req,dict) or set(req)!={"url","method","range"} or req["method"] not in ("GET","HEAD") or not isinstance(req["range"],str) or len(req["range"])>100:
            raise AdapterError("Invalid relay request")
        if self.blocked:raise bulk.Refusal(self.blocked)
        value=bulk.url(req["url"],self.j["host"])
        method=req["method"]
        if self.tool!="aria2" and bulk.auth_target(value):
            if value==self.seed:raise bulk.Refusal("Login/account seed; not requested")
            return {"status":404,"size":0},None,0,0
        if self.tool=="aria2" and value!=self.seed:raise AdapterError("Transfer URL outside exact seed")
        if self.requests>=MAX_REQUESTS or time.monotonic()>self.deadline:raise AdapterError("Adapter request/time budget")
        self.requests+=1
        if self.tool=="aria2" and not self.probed:
            candidate=ranges.Transfer(self.p,self.j,value,self.folder,self.run,self.robot)
            if candidate.probe():self.transfer=candidate
            self.probed=True
        if self.transfer:
            size=self.transfer.total
            first,last,status=range_slice(req["range"],size)
            length=last-first+1
            header={"status":status,"type":self.transfer.ctype,"length":length,"size":0 if method=="HEAD" else length,"accept_ranges":True}
            if status==206:header["range"]=f"bytes {first}-{last}/{size}"
            return header,self.transfer,first,0 if method=="HEAD" else length
        if value not in self.cache:
            if not self.robot.can_fetch(bulk.UA,value):
                self.blocked="robots.txt disallows request";raise bulk.Refusal(self.blocked)
            # Discovery tools find PDF URLs; they do not fetch arbitrary large binary files.
            if self.tool!="aria2" and urlsplit(value).path.lower().endswith(".pdf"):
                self.links.add(value)
                return {"status":200,"type":"application/pdf","size":0,"length":0},None,0,0
            maximum=min(bulk.MAX_BYTES-self.j["bytes"],bulk.FILE_BYTES if self.tool=="aria2" else min(bulk.HTML_BYTES,DISCOVERY_BYTES-self.spent))
            if maximum<=0:raise AdapterError("Adapter byte budget")
            delay=self.robot.crawl_delay(bulk.UA)
            if delay is not None:
                if delay>30:raise bulk.Refusal("Crawl delay exceeds automatic policy")
                time.sleep(max(0,delay-3))
            target=self.folder/("relay-"+hashlib.sha256(value.encode()).hexdigest())
            try:ctype=bulk.raw(value,self.j["host"],target,self.run,maximum)
            except bulk.Redirect as e:
                if self.tool=="aria2" or value==self.seed:
                    self.blocked=str(e);raise
                # The relay does not follow redirects: its local URL mapping
                # would otherwise give the crawler the wrong relative base.
                self.diagnostics["redirect"]+=1
                bulk.record_skip(self.j,value,"Adapter subrequest redirect; not followed")
                return {"status":404,"size":0},None,0,0
            except bulk.Refusal as e:
                self.blocked=str(e);raise
            except bulk.NotFound:
                self.diagnostics["not_found"]+=1
                return {"status":404,"size":0},None,0,0
            size=target.stat().st_size
            self.spent+=size;self.j["bytes"]+=size
            with target.open("rb") as f:pdf=f.read(5)==b"%PDF-"
            # Collect all explicit document candidates from actual fetched HTML
            # and public JSON; broker still enforces exact host and policy.
            if self.tool!="aria2" and ctype in ("text/html","application/xhtml+xml"):
                self.diagnostics["html"]+=1
                parser=bulk.Links(value);parser.feed(target.read_text(errors="replace"))
                self.collect(parser.links)
                bulk.record_source_candidates(self.j,parser)
            if self.tool!="aria2" and (ctype in ("application/json","text/json") or ctype.endswith("+json")):
                self.diagnostics["json"]+=1
                self.collect(bulk.json_pdf_links(value,target.read_bytes()))
            if pdf or ctype=="application/pdf":
                if self.tool!="aria2":
                    self.diagnostics["pdf"]+=1
                    self.links.add(value)
                    return {"status":200,"type":"application/pdf","size":0,"length":0},None,0,0
            elif self.tool=="aria2":raise AdapterError("Expected PDF from transfer URL")
            # Serve only content needed for public catalog discovery.
            elif ctype not in ("text/html","application/xhtml+xml","text/javascript","application/javascript","application/x-javascript","application/json","text/json","text/plain","text/css","application/xml","text/xml") and not ctype.endswith("+json"):
                self.diagnostics["unsupported"]+=1
                return {"status":415,"size":0},None,0,0
            self.cache[value]=(target,ctype,size)
        target,ctype,size=self.cache[value]
        first,last,status=range_slice(req["range"],size) if self.tool=="aria2" else (0,size-1,200)
        length=last-first+1
        header={"status":status,"type":ctype,"length":length,"size":0 if method=="HEAD" else length,"accept_ranges":self.tool=="aria2"}
        if status==206:header["range"]=f"bytes {first}-{last}/{size}"
        return header,target,first,0 if method=="HEAD" else length

def execute(p,j,tool,seed,folder,run,robot,*,diagnostics=False):
    """Execute a fixed adapter in a separate transient systemd service."""
    if tool not in TOOLS or not installed(tool):raise AdapterError("Adapter dependency unavailable: "+tool)
    if not RUNTIME.is_dir() or RUNTIME.is_symlink() or RUNTIME.stat().st_uid!=0 or RUNTIME.stat().st_mode&0o022:
        raise AdapterError("Trusted adapter runtime unavailable")
    user=pwd.getpwnam("mtk-download-adapter")
    if user.pw_uid in (0,pwd.getpwnam("mekanik").pw_uid,pwd.getpwnam("mtk-docworker").pw_uid):
        raise AdapterError("Invalid adapter identity")
    if LIB.is_symlink() or LIB.stat().st_uid!=0 or LIB.stat().st_mode&0o022:
        raise AdapterError("Untrusted runner code directory")
    relay=Relay(p,j,tool,folder,run,robot,seed)
    with tempfile.TemporaryDirectory(prefix="job-",dir=RUNTIME) as name:
        work=Path(name);work.chmod(0o755)
        (work/"request.json").write_text(json.dumps({"url":relay.seed}))
        (work/"request.json").chmod(0o644)
        out=work/"out";out.mkdir(mode=0o700);os.chown(out,user.pw_uid,user.pw_gid)
        sockpath=work/"broker.sock"
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as server:
            server.bind(str(sockpath));os.chown(sockpath,0,user.pw_gid);sockpath.chmod(0o660)
            server.listen(4);server.settimeout(0.25)
            unit="mtk-download-adapter-"+work.name+".service"
            interpreter=str(VENV if tool in ("scrapy","playwright") else Path("/usr/bin/python3"))
            runtime=1600 if tool=="aria2" else 210
            properties=[
                "User=mtk-download-adapter","Group=mtk-download-adapter","PrivateNetwork=yes","PrivateTmp=yes","PrivateDevices=yes",
                "NoNewPrivileges=yes","ProtectHome=yes","ProtectSystem=strict","ProtectKernelTunables=yes","ProtectKernelModules=yes",
                "ProtectControlGroups=yes","ProtectProc=invisible","CapabilityBoundingSet=","RestrictSUIDSGID=yes",
                "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6","IPAddressDeny=any","IPAddressAllow=localhost",
                "TemporaryFileSystem=/run:ro","BindPaths="+str(work)+":/run/mtk-adapter","BindReadOnlyPaths="+str(LIB)+":/run/mtk-code",
                "ReadWritePaths=/run/mtk-adapter/out","StandardOutput=journal","StandardError=journal",
                "InaccessiblePaths=/var/lib /var/log -/etc/multitek-document-pipeline.json -/etc/ssl/private",
                "MemoryMax=768M","CPUQuota=80%","TasksMax=128","Nice=15","UMask=0077","LimitFSIZE=220000000",
                "RuntimeMaxSec="+str(runtime),"TimeoutStopSec=10s"
            ]
            cmd=["/usr/bin/systemd-run","--quiet","--wait","--collect","--unit="+unit,"--service-type=exec"]
            cmd.extend("--property="+prop for prop in properties)
            cmd.extend(["--setenv=PLAYWRIGHT_BROWSERS_PATH=/opt/multitek-download-adapters/browsers",interpreter,"-E","-s","/run/mtk-code/download_adapter_runner.py",tool,"/run/mtk-adapter"])
            # Capture systemd-run launch errors separately from the unit journal.
            launch_log=tempfile.TemporaryFile()
            child=subprocess.Popen(cmd,stdout=launch_log,stderr=subprocess.STDOUT)
            failure=None
            try:
                while child.poll() is None and time.monotonic()<relay.deadline and not relay.blocked and relay.transport_error is None:
                    # Bound runner workspace accumulation (all network responses are separately capped).
                    usage=0;entries=0
                    for base,dirs,files in os.walk(out,followlinks=False):
                        entries+=len(dirs)+len(files)
                        for file in files:
                            try:usage+=(Path(base)/file).lstat().st_size
                            except FileNotFoundError:pass
                        if usage>300*1024**2 or entries>5000:break
                    if usage>300*1024**2 or entries>5000:raise AdapterError("Adapter workspace budget exceeded")
                    try:conn,_=server.accept()
                    except TimeoutError:continue
                    with conn:
                        conn.settimeout(5)
                        try:
                            _,uid,_=struct.unpack("3i",conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                            if uid!=user.pw_uid:continue
                            with conn.makefile("rb") as f:
                                line=f.readline(4097)
                                if not line.endswith(b"\n") or len(line)>4096:raise AdapterError("Request too large")
                                req=json.loads(line)
                            header,target,start,length=relay.response(req)
                            conn.sendall(json.dumps(header,separators=(",",":")).encode()+b"\n")
                            if length and isinstance(target,ranges.Transfer):
                                target.stream(conn,start,length)
                            elif length:
                                with target.open("rb") as f:
                                    f.seek(start)
                                    left=length
                                    while left:
                                        block=f.read(min(left,1024*1024))
                                        if not block:raise OSError("Short relay file")
                                        conn.sendall(block);left-=len(block)
                        except (bulk.TransportBlocked,bulk.TransportRetry) as e:
                            relay.transport_error=e
                        except bulk.Refusal as e:
                            relay.blocked=str(e)
                        except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError) as e:
                            # Never fall back around a refusal. Individual bad requests
                            # are isolated; report tool-level failure if no useful output.
                            failure=type(e).__name__
                            # Close connection; after a partial response aria2 detects a short body.
            finally:
                if child.poll() is None:
                    subprocess.run(["/usr/bin/systemctl","stop",unit],timeout=20,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                    try:child.wait(timeout=20)
                    except subprocess.TimeoutExpired:child.kill();child.wait()
            launch_log.seek(0,os.SEEK_END)
            launch_log.seek(max(0,launch_log.tell()-4000))
            launch_text=launch_log.read(4000).decode("utf-8","replace")
            launch_log.close()
            summary=f"exit={child.returncode}; relay_requests={relay.requests}; links={len(relay.links)}"
            if failure:summary+="; relay_error="+failure
            if diagnostics:
                print("ADAPTER "+tool+" "+summary,flush=True)
                print("UNIT: "+unit,flush=True)
                if launch_text.strip():print(launch_text,flush=True)
                try:
                    logs=subprocess.run(["/usr/bin/journalctl","-u",unit,"-n","30","--no-pager","-o","cat"],capture_output=True,timeout=10)
                    print(logs.stdout[-8000:].decode("utf-8","replace"),flush=True)
                    if logs.returncode:print("journalctl exit="+str(logs.returncode),flush=True)
                except (OSError,subprocess.SubprocessError) as exc:
                    print("Journal diagnostic unavailable: "+type(exc).__name__,flush=True)
            if relay.transport_error is not None:raise relay.transport_error
            if relay.blocked:raise bulk.Refusal(relay.blocked)
            if tool=="aria2":
                if child.returncode or (not relay.transfer and relay.seed not in relay.cache):raise AdapterError("aria2 transfer failed: "+summary)
                if relay.transfer:
                    cached=None;ctype=relay.transfer.ctype;size=relay.transfer.total
                else:cached,ctype,size=relay.cache[relay.seed]
                # Verify exact bytes against the broker response before ingestion.
                result=out/"transfer.pdf"
                fd=os.open(result,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
                dest=folder/"aria2-result.pdf"
                dest.unlink(missing_ok=True)
                try:
                    st=os.fstat(fd)
                    if not stat.S_ISREG(st.st_mode) or st.st_uid!=user.pw_uid or st.st_size!=size:raise AdapterError("aria2 output mismatch")
                    with os.fdopen(fd,"rb",closefd=False) as src,dest.open("xb") as dst:
                        shutil.copyfileobj(src,dst,1024*1024)
                    if relay.transfer:relay.transfer.verify(dest)
                    elif p.health.digest(cached)!=p.health.digest(dest):raise AdapterError("aria2 SHA mismatch")
                    worker=pwd.getpwnam("mtk-docworker");os.chown(dest,worker.pw_uid,worker.pw_gid);dest.chmod(0o400)
                finally:os.close(fd)
                return {"path":dest,"type":ctype,"links":[],"status":"complete","range_supported":bool(relay.transfer)}
            if tool=="playwright" and (out/"rendered.html").exists():
                parser=bulk.Links(relay.seed)
                parser.feed(read_regular(out/"rendered.html",5_000_000,user.pw_uid).decode("utf-8","replace"))
                relay.collect(parser.links)
                bulk.record_source_candidates(j,parser)
                if (out/"structured.json").exists():
                    relay.collect(bulk.json_pdf_links(relay.seed,read_regular(out/"structured.json",3_000_000,user.pw_uid)))
            return {"links":sorted(relay.links),"status":discovery_status(child.returncode,failure,relay.links),"detail":summary+"; "+",".join(k+"="+str(v) for k,v in relay.diagnostics.items())}
