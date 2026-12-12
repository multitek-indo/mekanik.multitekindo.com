#!/usr/bin/env python3
"""Root-owned orchestration; PDF/network tools run as mtk-docworker, never as root.
Install a root-owned COPY, not an executable from the web-writable Git checkout.
"""
import argparse
import csv
import fcntl
import hashlib
import ipaddress
import json
import os
import pwd
import grp
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager, closing
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit,urljoin
from urllib.robotparser import RobotFileParser
import xml.etree.ElementTree as ET
import document_health as health
import bulk_download as bulk
import download_range as ranges

MOUNT=Path("/home/office.multititekindo.com")
ROOT=MOUNT/"port3/MANUAL BOOK"
DATA=MOUNT/"mechanic-hub-data"
DB=DATA/"database"
VAULT=MOUNT/"document-pipeline-private"
CONTROL=Path("/var/lib/multitek-document-pipeline")
CONFIG=Path("/etc/multitek-document-pipeline.json")
BLOCKED={"software","private","restricted","firmware","eeprom",".git"}
ID=re.compile(r"[a-f0-9]{64}\Z")
MAX_BYTES=health.MAX_BYTES
STABLE=120
RETRIES=3
IDLE={"idle","published","discarded","failed"}
STATE=None

class Busy(Exception):pass

def read(path,default=None):
    if not path.exists() and default is not None:return default
    return json.loads(path.read_text())

def trusted_dir(path):
    if path.is_symlink() or not path.is_dir() or path.stat().st_uid!=0 or path.stat().st_mode&0o022:
        raise RuntimeError("Unsafe private directory: "+str(path))

def atomic(path,obj,mode=0o600,group=None):
    fd,name=tempfile.mkstemp(prefix=".pipeline-",dir=path.parent)
    try:
        with os.fdopen(fd,"w") as f:
            json.dump(obj,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
            os.fchmod(f.fileno(),mode)
            if group is not None:os.fchown(f.fileno(),0,group)
        os.replace(name,path)
        syncdir(path.parent)
    finally:Path(name).unlink(missing_ok=True)

def syncdir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)

def save():
    atomic(VAULT/"state.json",STATE)
    rows=sorted(STATE["records"].values(),key=lambda x:x.get("updated",0),reverse=True)
    counts={}
    for row in rows:counts[row["status"]]=counts.get(row["status"],0)+1
    # Never expose private absolute paths or network credentials.
    public=[{k:r[k] for k in ("id","path","status","reason","attempts","updated","backup","candidate","exports","origin","candidate_equivalent","publish_path","auto_audit_state") if k in r}
            for r in rows[:2000]]
    atomic(CONTROL/"status.json",{"schema":1,"updated":time.time(),"counts":counts,"rows":public,
           "sources":[{"id":k,"status":v.get("status","idle"),"remaining":len(v.get("queue",[])),"error":v.get("error","")} for k,v in STATE["sources"].items()],
           "bulk_jobs":bulk.public(STATE),"bulk_engine":STATE.get("bulk_engine",5),"bulk_throttle":STATE.get("bulk_throttle",{}),"bulk_error":STATE.get("bulk_error",""),"error":STATE.get("error","")},0o640,grp.getgrnam("mekanik").gr_gid)

def mark(key,rel,status,reason="",**kw):
    row=STATE["records"].setdefault(key,{"id":key,"path":rel,"attempts":0})
    row.update(status=status,reason=reason[:2000],updated=time.time(),**kw);save()
    print(status,rel,reason[:200],flush=True)
    return row

def ident(rel,sha):
    return hashlib.sha256((rel+"\0"+sha).encode()).hexdigest()

def path_for(rel,create=False):
    p=Path(rel)
    if not isinstance(rel,str) or "\\" in rel or p.is_absolute() or not p.parts or p.suffix.lower()!=".pdf" or any(x.startswith(".") or x.casefold() in BLOCKED for x in p.parts):
        raise ValueError("Unsafe relative path")
    current=ROOT
    for part in p.parts[:-1]:
        current=current/part
        if not current.exists() and create:
            current.mkdir(mode=0o750)
            os.chown(current,0,grp.getgrnam("mekanik").gr_gid)
            subprocess.run(["setfacl","-m","u:mekanik:rx,d:u:mekanik:rx",str(current)],check=True)
        if current.is_symlink() or not current.is_dir():raise ValueError("Unsafe directory")
    target=current/p.name
    if target.is_symlink() or (target.exists() and not target.is_file()):raise ValueError("Unsafe file")
    return target

def copy_checked(src,dest,expected=None):
    """Open regular file without following final symlink and copy stable bytes."""
    fd=os.open(src,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size>MAX_BYTES:raise health.Hold("SIZE_OR_FILE_TYPE")
        with os.fdopen(fd,"rb",closefd=False) as a,dest.open("xb") as b:
            remaining=st.st_size
            while remaining:
                block=a.read(min(remaining,1024*1024))
                if not block:raise Busy("Source shortened")
                b.write(block);remaining-=len(block)
            if a.read(1):raise Busy("Source grew")
            b.flush();os.fsync(b.fileno())
        after=os.fstat(fd)
        if (st.st_size,st.st_mtime_ns,st.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):
            raise Busy("Source changed during copy")
        sha=health.digest(dest)
        if expected and sha!=expected:raise Busy("Source hash changed")
        return sha
    finally:os.close(fd)

@contextmanager
def scratch():
    u=pwd.getpwnam("mtk-docworker")
    with tempfile.TemporaryDirectory(prefix="mtk-pipeline-",dir="/var/tmp") as d:
        folder=Path(d);os.chown(folder,u.pw_uid,u.pw_gid);folder.chmod(0o700)
        def run(args,limit=120):
            if args[0] not in ("qpdf","pdfinfo","pdftotext","pdftoppm","mutool","curl"):raise ValueError("Unexpected tool")
            tool=shutil.which(args[0],path="/usr/bin:/bin")
            if not tool:raise RuntimeError("Missing tool: "+args[0])
            result=subprocess.run([tool,*map(str,args[1:])],user=u.pw_uid,group=u.pw_gid,extra_groups=[],cwd=folder,
                env={"PATH":"/usr/bin:/bin","HOME":str(folder),"LC_ALL":"C"},capture_output=True,timeout=limit)
            return result
        def import_file(src,expected=None):
            dest=folder/"original.pdf"
            sha=copy_checked(src,dest,expected);os.chown(dest,u.pw_uid,u.pw_gid);dest.chmod(0o400)
            return dest,sha
        yield folder,run,import_file

@contextmanager
def index_guard(rel):
    """No mutation of approved/processed paths, no mutation during a batch."""
    with (DB/".incremental.lock").open("r+b") as a,(DB/".bulk-index.lock").open("r+b") as b:
        try:
            for f in (a,b):fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise Busy("Index worker active")
        if read(DB/"incremental-job.json",{"status":"idle"})["status"] not in IDLE or (DB/"full-ocr-stage.sqlite.work.sqlite").exists():
            raise Busy("Batch not idle")
        manifest=read(DATA/"inventory/full-approved.json")
        if manifest.get("schema")!=1 or not manifest.get("documents"):raise RuntimeError("Approval manifest unavailable")
        if any(x.get("path")==rel and x.get("approved") is True for x in manifest["documents"]):raise Busy("Baseline path protected")
        with closing(sqlite3.connect((DB/"manuals.sqlite").as_uri()+"?mode=ro",uri=True,timeout=1)) as c:
            for table in ("docs","incremental_done","bulk_done"):
                if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone() and c.execute("SELECT 1 FROM "+table+" WHERE rel=?",(rel,)).fetchone():
                    raise Busy("Indexed or processed path protected")
        yield

def backup_original(key,source,sha):
    target=VAULT/"originals"/(key+".pdf")
    if target.exists():
        if target.is_symlink() or health.digest(target)!=sha:raise RuntimeError("Backup conflict")
    else:
        temp=VAULT/"originals"/("."+key+".tmp")
        temp.unlink(missing_ok=True)
        copy_checked(source,temp,sha)
        os.link(temp,target);temp.unlink();syncdir(target.parent)
    return target

@contextmanager
def destination_stage(candidate,target,sha,owner):
    """Keep the final atomic operation inside the destination mount namespace."""
    with tempfile.TemporaryDirectory(prefix=".mtk-stage-",dir=target.parent) as name:
        folder=Path(name)
        # Inherited storage ACLs must not expose incomplete files.
        subprocess.run(["setfacl","-b","-k",str(folder)],check=True)
        folder.chmod(0o700)
        tmp=folder/"payload"
        copy_checked(candidate,tmp,sha)
        uid=owner.st_uid if owner.st_uid!=pwd.getpwnam("mekanik").pw_uid else 0
        os.chown(tmp,uid,owner.st_gid)
        tmp.chmod(0o640)
        subprocess.run(["setfacl","-m","u:mekanik:r--",str(tmp)],check=True)
        with tmp.open("rb") as f:os.fsync(f.fileno())
        yield tmp

def install_bytes(candidate,target,sha,old=None):
    owner=old if old is not None else target.parent.stat()
    with destination_stage(candidate,target,sha,owner) as tmp:
        # link() is atomic and fails rather than overwriting an occupied name.
        try:os.link(tmp,target)
        except FileExistsError:raise Busy("Destination conflict; review required")
        syncdir(target.parent)

def replace_source(key,rel,original_sha,original_sig,candidate=None):
    """Backup before removal; replacement atomic via rename, never modify inode in place."""
    with index_guard(rel):
        target=path_for(rel)
        if not target.exists() or health.sig(target)!=original_sig or health.digest(target)!=original_sha:
            raise Busy("Source changed; rescan")
        if keep_requested(rel,original_sha,original_sig):
            raise Busy("Administrator chose to retain original")
        old=target.stat()
        backup_original(key,target,original_sha)
        row=STATE["records"][key]
        row["backup"]=True;save()
        if candidate is None:
            if health.sig(target)!=original_sig or health.digest(target)!=original_sha:raise Busy("Source changed")
            if keep_requested(rel,original_sha,original_sig):raise Busy("Administrator chose to retain original")
            target.unlink();syncdir(target.parent)
            mark(key,rel,"QUARANTINED",row["reason"],backup=True)
        else:
            # Stage inside the target directory's mount; the original
            # remains backed up in the vault before atomic replacement.
            sha=health.digest(candidate)
            with destination_stage(candidate,target,sha,old) as tmp:
                if health.sig(target)!=original_sig or health.digest(target)!=original_sha:raise Busy("Source changed")
                if keep_requested(rel,original_sha,original_sig):raise Busy("Administrator chose to retain original")
                os.replace(tmp,target);syncdir(target.parent)
                mark(key,rel,"REPLACED","Validated normalized/redownloaded copy; original archived",backup=True,replacement_sha=sha)


def registered_url(url):
    u=urlsplit(url)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.port not in (None,443) or u.fragment:
        raise ValueError("Only public HTTPS URLs permitted")
    return u

def fetch(url,target,run,host,maximum=MAX_BYTES):
    u=registered_url(url)
    if u.hostname!=host:raise ValueError("Cross-host URL refused")
    addresses=socket.getaddrinfo(host,443,socket.AF_INET,socket.SOCK_STREAM)
    ips=sorted({a[4][0] for a in addresses})
    if not ips or not all(ipaddress.ip_address(ip).is_global for ip in ips):raise ValueError("Non-public host refused")
    time.sleep(3)
    r=run(["curl","--proto","=https","--noproxy","*","--resolve",host+":443:"+ips[0],
           "--connect-timeout","15","--max-time","180","--speed-time","30","--speed-limit","1024",
           "--limit-rate","250K","--max-filesize",str(maximum),"--silent","--show-error",
           "--output",str(target),"--write-out","%{http_code}",url],190)
    if r.returncode or r.stdout!=b"200":
        raise Busy("Remote transfer stopped: HTTP "+r.stdout.decode("ascii","replace")+" / curl "+str(r.returncode))
    if not target.is_file() or target.stat().st_size>maximum:raise Busy("Transfer size limit")

def robots(url,folder,run,host):
    target=folder/"robots.txt"
    fetch("https://"+host+"/robots.txt",target,run,host,500000)
    r=RobotFileParser();r.parse(target.read_text(errors="replace").splitlines())
    if not r.can_fetch("curl",url):raise Busy("robots.txt disallows request")
    return r

def redownload(rel,folder,run,cfg):
    url=cfg.get("redownload",{}).get(rel)
    if not url:return None
    host=registered_url(url).hostname
    robots(url,folder,run,host)
    out=folder/"redownload.pdf";fetch(url,out,run,host)
    return health.normalize(out,folder,run)[0]

def keep_requested(rel,sha,signature):
    """Honor the legacy failure-review decision for the current fingerprint."""
    decisions=read(DB/"auto-index-state.json",{}).get("decisions",{})
    for digest in (sha,None):
        key=hashlib.sha256(json.dumps([rel,[digest,signature]],ensure_ascii=True,separators=(",",":")).encode()).hexdigest()
        if decisions.get(key,{}).get("action")=="keep":return True
    return False

def process_local(cfg):
    scan=read(DATA/"inventory/maintenance-scan.json",{"documents":[]})
    held=read(DB/"auto-index-state.json",{}).get("rejected",{})
    for r in scan["documents"]:
        rel=r["path"];entry=held.get(rel,{})
        invalid=r.get("status")=="invalid"
        if not invalid and (r.get("status")!="new" or entry.get("fingerprint")!=[r.get("sha256"),r.get("signature")]):continue
        if not r.get("signature"):continue
        try:
            src=path_for(rel)
            if health.sig(src)!=r["signature"] or time.time()-src.stat().st_mtime<STABLE:continue
            if src.stat().st_size>MAX_BYTES:continue
            sha=health.digest(src)
            if r.get("sha256") and r["sha256"]!=sha:continue
            key=ident(rel,sha);old=STATE["records"].get(key,{})
            if keep_requested(rel,sha,r["signature"]):
                if old.get("status")!="KEPT":mark(key,rel,"KEPT","Administrator chose to retain original",sha=sha,signature=r["signature"])
                continue
            if old.get("status") in ("QUARANTINED","REPLACED","RESTORED","REVIEW","PERMISSION","VALID","ARCHIVED") or old.get("due",0)>time.time():continue
            if entry.get("reason","").startswith("HOLD:"):
                mark(key,rel,"PERMISSION",entry["reason"]);continue
            attempt=old.get("attempts",0)+1
            mark(key,rel,"CHECKING",attempts=attempt,sha=sha,signature=r["signature"])
            with scratch() as (folder,run,copy):
                original,_=copy(src,sha)
                try:
                    candidate,pages,kind=health.normalize(original,folder,run)
                    if kind=="NORMALIZED":replace_source(key,rel,sha,r["signature"],candidate)
                    else:mark(key,rel,"VALID","Structure valid; existing index failure needs review",attempts=attempt)
                except health.Hold as exc:
                    reason=str(exc)
                    if reason.startswith("PERMISSION"):
                        mark(key,rel,"PERMISSION",reason);return True
                    repaired=None
                    if reason.startswith(("PDFINFO_FAILED","QPDF_FATAL","INVALID_HEADER")):
                        repaired=health.reconstruct(original,folder,run)
                    if repaired:
                        dst=VAULT/"candidates"/(key+".pdf")
                        if not dst.exists():copy_checked(repaired[0],dst)
                        mark(key,rel,"REVIEW","Structural repair candidate; completeness not proven",candidate=True,candidate_sha=health.digest(dst),attempts=attempt)
                    else:
                        try:
                            candidate=redownload(rel,folder,run,cfg)
                        except health.Hold as redownload_error:
                            candidate=None
                            reason+="; redownload: "+str(redownload_error)
                        except Busy as remote_error:
                            if any(x in str(remote_error) for x in ("HTTP 401","HTTP 403","HTTP 429","robots.txt disallows","Non-public host")):
                                mark(key,rel,"REVIEW",str(remote_error),attempts=attempt);return True
                            candidate=None
                            reason+="; redownload: "+str(remote_error)
                        if candidate is not None:
                            replace_source(key,rel,sha,r["signature"],candidate)
                        elif attempt>=RETRIES:
                            if cfg.get("quarantine_failed") is True and (reason.startswith("INVALID_HEADER") or any(x in reason.lower() for x in ("couldn\'t find trailer","couldn\'t read xref","unable to find trailer","damaged pdf","invalid xref","unexpected eof","top-level pages object"))):
                                mark(key,rel,"QUARANTINE_PENDING",reason,attempts=attempt)
                                replace_source(key,rel,sha,r["signature"])
                            else:mark(key,rel,"REVIEW",reason,attempts=attempt)
                        else:mark(key,rel,"RETRY",reason,attempts=attempt,due=time.time()+120*2**(attempt-1))
            return True
        except Busy as exc:
            # Index contention and remote errors are not proof of corruption.
            if "key" in locals() and STATE["records"].get(key,{}).get("path")==rel:
                mark(key,rel,"WAIT",str(exc),attempts=old.get("attempts",0),due=time.time()+120)
            return True
        except FileNotFoundError:continue
    return False

def clean_name(value):
    s=re.sub(r'[\\/:*?"<>|\x00-\x1f]',"_",value).strip(" .")
    # Bound UTF-8 bytes, not just characters.
    return s.encode("utf-8")[:160].decode("utf-8","ignore") or "document"

class Links(HTMLParser):
    def __init__(self,url,host):
        super().__init__();self.url=url;self.host=host;self.links={}
    def handle_starttag(self,tag,attrs):
        if tag!="a":return
        a=dict(attrs);url=urljoin(self.url,a.get("href") or "")
        u=urlsplit(url)
        if u.scheme=="https" and u.hostname==self.host and u.path.lower().endswith(".pdf") and not u.fragment:
            self.links[url]=clean_name(a.get("download") or Path(u.path).name)

def publish_new(rel,candidate):
    sha=health.digest(candidate)
    try:
        existing=path_for(rel)
        if existing.exists() and health.digest(existing)==sha:return "DUPLICATE"
    except ValueError:
        pass
    with index_guard(rel):
        target=path_for(rel,create=True)
        if target.exists():
            if health.digest(target)==sha:return "DUPLICATE"
            raise Busy("Destination conflict; review required")
        # Deduplicate within brand, independent of catalog URL.
        brand=ROOT/Path(rel).parts[0]
        for p in brand.rglob("*"):
            if p.is_file() and not p.is_symlink() and p.suffix.lower()==".pdf" and p.stat().st_size==candidate.stat().st_size and health.digest(p)==sha:
                return "DUPLICATE"
        install_bytes(candidate,target,sha)
        return "IMPORTED"

def process_sources(cfg):
    for conf in cfg.get("sources",[]):
        if conf.get("enabled") is not True:continue
        sid=conf["id"];brand=clean_name(conf["brand"]);host=conf["host"]
        if not re.fullmatch(r"[a-z0-9_-]{1,50}",sid) or brand!=conf["brand"] or brand.casefold() in BLOCKED:raise ValueError("Invalid source configuration")
        source=STATE["sources"].setdefault(sid,{"queue":[],"seen":{},"next":0})
        if source.get("blocked") and source.get("resume_token")==conf.get("resume_token"):continue
        if source.get("blocked"):
            source.update(blocked=False,failures=0,due=0)
        if source.get("due",0)>time.time():continue
        try:
            with scratch() as (folder,run,_):
                queue=source["queue"]
                if not queue:
                    if source.get("next",0)>time.time():continue
                    for item in conf.get("direct",[]):
                        queue.append({"type":"pdf","url":item["url"],"model":clean_name(item["model"]),"name":clean_name(item["name"])})
                    if conf.get("sitemap"):
                        sitemap=conf["sitemap"];r=robots(sitemap,folder,run,host)
                        xml=folder/"sitemap.xml";fetch(sitemap,xml,run,host,5_000_000)
                        root=ET.fromstring(xml.read_bytes())
                        if root.tag.split("}")[-1]!="urlset":raise Busy("Only explicit urlset sitemaps supported")
                        pages=[]
                        for n in root.iter():
                            if n.tag.split("}")[-1]!="loc":continue
                            u=(n.text or "").strip();parsed=urlsplit(u)
                            if parsed.scheme=="https" and parsed.hostname==host and any(parsed.path.startswith(prefix) for prefix in conf["prefixes"]) and r.can_fetch("curl",u):
                                pages.append(u)
                        if len(set(pages))>250:raise Busy("Sitemap page limit")
                        queue.extend({"type":"page","url":u} for u in sorted(set(pages)))
                    source["next"]=time.time()+max(86400,int(conf.get("interval",86400)))
                    source["status"]="queued";save()
                    if not queue:continue
                item=queue[0];url=item["url"]
                robots(url,folder,run,host)
                if item["type"]=="page":
                    html=folder/"product.html";fetch(url,html,run,host,5_000_000)
                    parser=Links(url,host);parser.feed(html.read_text(errors="replace"))
                    model=clean_name(urlsplit(url).path.rstrip("/").split("/")[-1].upper())
                    if len(parser.links)>100 or len(queue)+len(parser.links)>2000:raise Busy("PDF link or queue limit")
                    queue.extend({"type":"pdf","url":u,"model":model,"name":name} for u,name in parser.links.items() if u not in source["seen"])
                elif url not in source["seen"]:
                    name=item["name"]
                    if not name.lower().endswith(".pdf"):name+=".pdf"
                    rel=brand+"/"+item["model"]+"/"+name
                    original=folder/"download.pdf";fetch(url,original,run,host)
                    sha=health.digest(original);key=ident(rel,sha)
                    try:
                        candidate,_,_=health.normalize(original,folder,run)
                        status=publish_new(rel,candidate)
                        mark(key,rel,status,"Registered source")
                    except health.Hold as exc:
                        backup_original(key,original,sha)
                        mark(key,rel,"RETRY_DOWNLOAD" if str(exc).startswith(("PDFINFO_FAILED","QPDF_FATAL","INVALID_HEADER")) else "REVIEW","Downloaded source: "+str(exc),backup=True,sha=sha,origin="download",url=url,source_id=sid,attempts=1,due=time.time()+120)
                    source["seen"][url]=key
                queue.pop(0);source.update(status="queued" if queue else "idle",error="",due=0,failures=0);save()
            return True
        except (Busy,subprocess.SubprocessError,OSError,ValueError) as exc:
            count=source.get("failures",0)+1
            # Explicit access refusals pause immediately; transient failures back off.
            blocked=any(x in str(exc) for x in ("HTTP 401","HTTP 403","HTTP 429","robots.txt disallows","Non-public host"))
            paused=blocked or count>=3
            source.update(status="paused" if paused else "retry",error=str(exc)[:300],failures=count,blocked=blocked,resume_token=conf.get("resume_token"),
                          due=time.time()+(86400 if paused else 300*count))
            save();return True
    return False

def bulk_candidate_path(row):
    rel=Path(row["path"])
    model,name=bulk.document_names(__import__("sys").modules[__name__],{"name":rel.name,"model":rel.parent.name},row["url"])
    return str(Path(rel.parts[0])/model/name)

def audit_bulk_row(key,row,automatic=False):
    """The same strict offline proof for manual and opt-in automatic audits."""
    rel=row["path"];attempt=row.get("attempts",0)+1
    extra={"auto_audit_state":"passed"} if automatic else {}
    if automatic:
        # Durable at-most-once automatic attempt, even after process interruption.
        mark(key,rel,"REVIEW","Automatic archive audit started; if interrupted, review manually",
             attempts=attempt,auto_audit_state="started",candidate_equivalent=False)
    try:
        if not row.get("backup") or not row.get("sha"):raise ValueError("No archived original")
        if automatic:
            archived=VAULT/"originals"/(key+".pdf")
            st=archived.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_size>64*1024**2:raise health.Hold("AUTO_ARCHIVE_SIZE_OR_TYPE; manual review")
        with scratch() as (folder,run,copy):
            original,_=copy(VAULT/"originals"/(key+".pdf"),row["sha"])
            candidate,pages,kind=health.normalize(original,folder,run,review_other=True)
            sha=health.digest(candidate);dst=VAULT/"candidates"/(key+".pdf")
            if not dst.exists():
                temp=dst.with_name("."+key+".audit")
                temp.unlink(missing_ok=True)
                try:
                    copy_checked(candidate,temp,sha)
                    os.link(temp,dst);syncdir(dst.parent)
                finally:temp.unlink(missing_ok=True)
            if health.digest(dst)!=sha:raise ValueError("Existing candidate differs; retain for operator review")
            target=bulk_candidate_path(row)
            mark(key,rel,"REVIEW",("Unchanged valid archived PDF" if kind=="VALID" else "Full text/render equivalence audit passed")+" ("+str(pages)+" pages); explicit publication approval required",attempts=attempt,candidate=True,candidate_sha=sha,candidate_equivalent=True,publish_path=target,**extra)
    except (Busy,health.Hold,ValueError,OSError,subprocess.SubprocessError) as e:
        extra={"auto_audit_state":"failed"} if automatic else {}
        mark(key,rel,"REVIEW","Archived audit failed: "+str(e),attempts=attempt,candidate_equivalent=False,**extra)
    return True

def process_bulk_archive():
    """Explicit admin retry always takes priority; no automatic publication."""
    for key,row in list(STATE["records"].items()):
        if row.get("origin")!="bulk" or row["status"]!="RETRY_BULK" or row.get("due",0)>time.time():continue
        if not bulk.intel.resource_budget(__import__("sys").modules[__name__])[0]:return False
        return audit_bulk_row(key,row)
    return False

def auto_audit_eligible(key,row):
    sha=row.get("sha","");rel=row.get("path","")
    return (isinstance(key,str) and ID.fullmatch(key) is not None
            and isinstance(sha,str) and ID.fullmatch(sha) is not None
            and isinstance(rel,str) and bool(rel) and ident(rel,sha)==key
            and row.get("origin")=="bulk" and row.get("status")=="REVIEW"
            and row.get("backup") is True and not row.get("candidate")
            and not row.get("candidate_equivalent") and not row.get("auto_audit_state")
            and row.get("attempts",0)==0
            and isinstance(row.get("reason"),str) and row["reason"].startswith("OTHER_QPDF_WARNING:"))

def process_auto_archive(cfg):
    """Opt-in, one archived warning per recovery cycle, normal resource budget only."""
    if cfg.get("auto_archive_audit") is not True:return False
    # Never compete with queued administrator recovery actions or retries.
    if any(ID.fullmatch(f.stem) for f in (CONTROL/"requests").glob("*.json")):return False
    if any(r.get("status") in ("RETRY_BULK","RETRY_DOWNLOAD") for r in STATE["records"].values()):return False
    current=__import__("sys").modules[__name__]
    if bulk.intel.resource_budget(current)[0]!=bulk.intel.BATCH_ITEMS:return False
    for key,row in sorted(STATE["records"].items(),key=lambda kv:kv[1].get("updated",0)):
        if auto_audit_eligible(key,row):
            return audit_bulk_row(key,row,automatic=True)
    return False

def publish_bulk_candidate(key,row):
    if row.get("origin")!="bulk" or row.get("status")!="REVIEW" or not row.get("candidate_equivalent") or not row.get("candidate") or not row.get("backup"):
        raise ValueError("Equivalent bulk candidate not available")
    rel=row["path"];target=bulk_candidate_path(row)
    if target!=row.get("publish_path"):raise ValueError("Candidate destination changed")
    if health.digest(VAULT/"originals"/(key+".pdf"))!=row.get("sha"):raise ValueError("Original archive changed")
    with scratch() as (folder,run,copy):
        candidate,_=copy(VAULT/"candidates"/(key+".pdf"),row["candidate_sha"])
        health.inspect(candidate,run)
        if health.check(candidate,run).returncode:raise ValueError("Candidate structure changed")
        try:status=publish_new(target,candidate)
        except Busy as e:
            if str(e) in ("Destination conflict; review required","Baseline path protected","Indexed or processed path protected"):
                raise ValueError(str(e)) from e
            raise
    mark(key,rel,status,"Administrator approved audited bulk candidate: "+target,published_path=target)

def process_archived(cfg):
    if process_bulk_archive():return True
    for key,row in list(STATE["records"].items()):
        if row.get("origin")!="download" or row["status"]!="RETRY_DOWNLOAD" or row.get("due",0)>time.time():continue
        conf=next((s for s in cfg.get("sources",[]) if s["id"]==row.get("source_id") and s.get("enabled") is True),None)
        if not conf:
            mark(key,row["path"],"REVIEW","Registered source disabled or missing");return True
        attempt=row.get("attempts",0)+1
        rel=row["path"]
        try:
            with scratch() as (folder,run,_):
                url=row["url"];host=conf["host"]
                robots(url,folder,run,host)
                fresh=folder/"redownload.pdf";fetch(url,fresh,run,host)
                candidate,_,_=health.normalize(fresh,folder,run)
                status=publish_new(rel,candidate)
                mark(key,rel,status,"Redownload validated; original archived",attempts=attempt)
        except (Busy,health.Hold,subprocess.SubprocessError) as exc:
            denied=any(x in str(exc) for x in ("HTTP 401","HTTP 403","HTTP 429","robots.txt disallows","PERMISSION"))
            mark(key,rel,"REVIEW" if denied or attempt>=RETRIES else "RETRY_DOWNLOAD",str(exc),attempts=attempt,due=time.time()+120*2**min(attempt-1,2))
        return True
    return False

def export_review(key,row,kind):
    if kind=="original" and row.get("backup"):src=VAULT/"originals"/(key+".pdf");sha=row.get("sha")
    elif kind=="candidate" and row.get("candidate"):src=VAULT/"candidates"/(key+".pdf");sha=row.get("candidate_sha")
    else:raise ValueError("File not available for export")
    if not sha or src.stat().st_size>32*1024*1024:raise ValueError("Use authorized SSH for files over 32 MiB")
    directory=CONTROL/"exports"
    if sum(p.stat().st_size for p in directory.glob("*.pdf"))+src.stat().st_size>128*1024*1024:raise ValueError("Export quota reached; retry after expiration")
    target=directory/(key+"-"+kind+".pdf");tmp=directory/("."+key+"-"+kind+".tmp")
    tmp.unlink(missing_ok=True)
    try:
        copy_checked(src,tmp,sha);os.chown(tmp,0,grp.getgrnam("mekanik").gr_gid);tmp.chmod(0o640)
        os.replace(tmp,target);syncdir(directory)
        row.setdefault("exports",{})[kind]={"sha":sha,"expires":time.time()+3600};save()
    finally:tmp.unlink(missing_ok=True)

def expire_exports():
    for key,row in STATE["records"].items():
        for kind,meta in list(row.get("exports",{}).items()):
            if meta["expires"]<=time.time():
                (CONTROL/"exports"/(key+"-"+kind+".pdf")).unlink(missing_ok=True)
                del row["exports"][kind]

def request_one():
    directory=CONTROL/"requests"
    for path in sorted(p for p in directory.iterdir() if ID.fullmatch(p.stem) and p.suffix==".json")[:20]:
        if not ID.fullmatch(path.stem) or path.suffix!=".json":continue
        try:
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):raise ValueError("Invalid request")
                raw=f.read(1025)
            if len(raw)>1024:raise ValueError("Invalid request size")
            req=json.loads(raw);key=req["id"]
            if set(req)!={"id","action"} or key!=path.stem or not ID.fullmatch(key):raise ValueError("Invalid request")
            row=STATE["records"][key];rel=row["path"]
            if req["action"]=="restore" and row["status"] in ("QUARANTINED","QUARANTINE_PENDING") and row.get("backup"):
                original=VAULT/"originals"/(key+".pdf")
                with index_guard(rel):
                    target=path_for(rel,create=True)
                    if target.exists():raise ValueError("Destination occupied")
                    install_bytes(original,target,row["sha"])
                    mark(key,rel,"RESTORED","Original restored; automatic quarantine suppressed",backup=True)
            elif req["action"]=="retry" and row["status"] in ("REVIEW","VALID","WAIT","RETRY","RESTORED"):
                if row.get("origin")=="bulk":
                    if not row.get("backup"):raise ValueError("Archived bulk original unavailable")
                    mark(key,rel,"RETRY_BULK","Administrator requested offline archive audit",attempts=0,due=0,candidate_equivalent=False)
                else:mark(key,rel,"RETRY_DOWNLOAD" if row.get("origin")=="download" else "RETRY","Administrator requested review",attempts=0,due=0)
            elif req["action"]=="publish_candidate":
                publish_bulk_candidate(key,row)
            elif req["action"] in ("export_original","export_candidate"):
                export_review(key,row,req["action"].split("_",1)[1])
            else:raise ValueError("Action unavailable")
        except Busy:return False
        except (OSError,ValueError,KeyError,TypeError) as exc:
            STATE["error"]="Request rejected: "+str(exc)[:200];save()
        path.unlink(missing_ok=True);return True
    return False

def import_hikari():
    """Import trusted prior audit results; recheck candidate and source SHA, no overwrite."""
    work=MOUNT/"httrack-recovery/HIKARI"
    audit=(work/"audit-latest").resolve(strict=True)
    run=(work/"curl-latest").resolve(strict=True)
    for folder,prefix in ((audit,"AUDIT-"),(run,"CURL-")):
        if folder.parent!=work.resolve() or not folder.name.startswith(prefix):raise ValueError("Unexpected HIKARI run")
    report=audit/"report.tsv"
    if report.is_symlink() or report.stat().st_uid!=0 or report.stat().st_mode&0o022:raise ValueError("Audit report not trusted")
    with (run/"publication.tsv").open(newline="",encoding="utf-8") as f:rows=list(csv.DictReader(f,delimiter="\t"))
    by_sha={(r["SHA256"],r["MODEL"],r["NAME"]):r for r in rows if r["STATUS"]=="HOLD_QPDF"}
    with report.open(newline="",encoding="utf-8") as f:audits=list(csv.DictReader(f,delimiter="\t"))
    source=STATE["sources"].setdefault("hikari",{"queue":[],"seen":{},"next":0})
    for item in rows:
        if item["STATUS"] in ("IMPORTED","DUPLICATE"):
            source["seen"][item["URL"]]="prior-download"
    for row in audits:
        src=by_sha.get((row["ORIGINAL_SHA"],row["MODEL"],row["NAME"]))
        if not src or src["MODEL"]!=row["MODEL"] or src["NAME"]!=row["NAME"]:raise ValueError("Audit provenance mismatch")
        rel="HIKARI/"+clean_name(row["MODEL"])+"/"+clean_name(row["NAME"])
        key=ident(rel,row["ORIGINAL_SHA"])
        if STATE["records"].get(key,{}).get("status") in ("IMPORTED","DUPLICATE","REVIEW"):
            source["seen"][src["URL"]]=key
            continue
        original=run/"pdf"/(hashlib.sha256(src["URL"].encode()).hexdigest()[:20]+".pdf")
        if original.is_symlink() or health.digest(original)!=row["ORIGINAL_SHA"]:raise ValueError("Original changed")
        if row["STATUS"] not in ("PASS_NORMALIZED","PASS_ORIGINAL"):
            backup_original(key,original,row["ORIGINAL_SHA"])
            mark(key,rel,"REVIEW",row["DETAIL"],backup=True,sha=row["ORIGINAL_SHA"],origin="download",url=src["URL"],source_id="hikari");source["seen"][src["URL"]]=key;save();continue
        candidate=Path(row["CANDIDATE"])
        if candidate.parent!=audit/"candidates" or candidate.is_symlink() or candidate.stat().st_uid!=0 or candidate.stat().st_mode&0o022:raise ValueError("Untrusted audit candidate")
        with scratch() as (folder,tool,copy):
            checked,_=copy(candidate,row["CANDIDATE_SHA"])
            if health.inspect(checked,tool)!=int(row["PAGES"]) or health.check(checked,tool).returncode:
                raise ValueError("Candidate failed revalidation")
            backup_original(key,original,row["ORIGINAL_SHA"])
            try:
                status=publish_new(rel,checked)
            except Busy as exc:
                if str(exc) not in ("Destination conflict; review required","Baseline path protected","Indexed or processed path protected"):
                    raise
                # A conflict is document-specific, not a reason to block other imports.
                dst=VAULT/"candidates"/(key+".pdf")
                candidate_sha=health.digest(checked)
                if not dst.exists():copy_checked(checked,dst,candidate_sha)
                if health.digest(dst)!=candidate_sha:raise RuntimeError("Audit candidate archive conflict")
                mark(key,rel,"REVIEW","Validated candidate; destination already protected or occupied",backup=True,sha=row["ORIGINAL_SHA"],candidate=True,candidate_sha=candidate_sha,origin="download",url=src["URL"],source_id="hikari")
            else:
                mark(key,rel,status,"Prior full-page audit + hash/structure revalidation",backup=True,sha=row["ORIGINAL_SHA"],origin="download",url=src["URL"],source_id="hikari")
            source["seen"][src["URL"]]=key;save()
    STATE["hikari_import_complete"]=True
    save()
    print("HIKARI AUDIT IMPORT COMPLETE",flush=True)

def main():
    global STATE
    p=argparse.ArgumentParser();p.add_argument("--import-hikari-audit",action="store_true");args=p.parse_args()
    os.umask(0o077)
    if os.geteuid()!=0 or not MOUNT.is_mount() or ROOT.resolve()!=ROOT or DB.resolve()!=DB or VAULT.resolve()!=VAULT:
        raise RuntimeError("Storage/root preflight failed")
    for d in (VAULT,CONTROL,VAULT/"originals",VAULT/"candidates",VAULT/"incoming",CONTROL/"exports"):trusted_dir(d)
    requests=CONTROL/"requests"
    if requests.is_symlink() or not requests.is_dir() or requests.stat().st_uid!=0 or requests.stat().st_gid!=grp.getgrnam("mekanik").gr_gid or requests.stat().st_mode&0o007:raise RuntimeError("Unsafe request directory")
    if VAULT.stat().st_dev!=ROOT.stat().st_dev or shutil.disk_usage(VAULT).free<2*1024**3:raise RuntimeError("Storage unavailable")
    if CONFIG.is_symlink() or CONFIG.stat().st_uid!=0 or CONFIG.stat().st_mode&0o022:raise RuntimeError("Unsafe configuration")
    cfg=read(CONFIG)
    if cfg.get("schema")!=1 or not isinstance(cfg.get("sources",[]),list) or len(cfg.get("sources",[]))>20 or not isinstance(cfg.get("redownload",{}),dict):raise RuntimeError("Invalid configuration")
    if type(cfg.get("auto_archive_audit",False)) is not bool:raise RuntimeError("Invalid automatic archive audit policy")
    with (VAULT/".lock").open("a+b") as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        STATE=read(VAULT/"state.json",{"schema":1,"records":{},"sources":{}})
        # Idle ticks need not rewrite the entire state and status snapshot.
        if (not args.import_hikari_audit and STATE.get("bulk_engine")==6
            and time.time()<STATE.get("recovery_due",0)
            and not bulk.ready(__import__("sys").modules[__name__])
            and not any(requests.glob("*.json"))):
            return 0
        STATE["error"]=""
        try:
            if args.import_hikari_audit:import_hikari()
            else:
                expire_exports()
                request_one()
                bulk.submit(__import__("sys").modules[__name__])
                if cfg.get("import_hikari_audit") is True and not STATE.get("hikari_import_complete"):
                    import_hikari()
                # Single writer and existing index_guard remain authoritative.
                # Recovery retains its 120-second cadence and priority when due.
                # The faster timer permits bounded bulk batches between recovery.
                current=__import__("sys").modules[__name__]
                STATE["bulk_engine"]=6
                if time.time()>=STATE.get("recovery_due",0):
                    local_done=process_local(cfg)
                    archived_done=process_archived(cfg)
                    auto_done=False
                    if not local_done and not archived_done:
                        auto_done=process_auto_archive(cfg)
                    if not auto_done:process_sources(cfg)
                    STATE["recovery_due"]=time.time()+bulk.intel.RECOVERY_INTERVAL
                else:
                    bulk.work_batch(current)
                ranges.prune(current)
        except (Busy,subprocess.SubprocessError,OSError,ValueError,RuntimeError,sqlite3.Error) as exc:
            STATE["error"]=str(exc)[:500];save();print("PIPELINE PAUSED:",exc,flush=True)
            return 1
        finally:save()
    return 0

if __name__=="__main__":raise SystemExit(main())
