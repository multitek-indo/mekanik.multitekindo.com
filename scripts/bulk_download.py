"""Bounded public HTTPS bulk acquisition; external adapters use a separate relay sandbox."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import tempfile
import shutil
import time
import uuid
from html.parser import HTMLParser
from urllib.parse import urlsplit,urljoin,unquote,parse_qsl
from urllib.robotparser import RobotFileParser
import xml.etree.ElementTree as ET
import download_intelligence as intel

# Only populated within a bounded production batch; never persisted.
_ROBOTS_CACHE=None

JOB=re.compile(r"[0-9a-f]{32}\Z")
HOST=re.compile(r"(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
BRAND=re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,59}\Z")
BLOCKED={"private","software","restricted","firmware","eeprom","lan","local","localhost","internal","test","invalid"}
UA="MultitekManualCrawler/1.0"
DISCOVERY=("httrack","wget","scrapy","playwright")
MODES=("auto","deep","direct","aria2",*DISCOVERY)
PUBLIC_QUERY={"page","p","offset","limit","size","pagesize","page_size","category","cat","lang","language","model","id","type","search","q","keyword","sort","order","product","productid","group","series","download","file","name","format"}
TYPICAL_CATALOG={"www.typicalinternational.com","typicalinternational.com"}
TYPICAL_ASSET="img.typicalinternational.com"
MAX_JOBS=100
MAX_ACTIVE=5
MAX_PAGES=100
MAX_FILES=300
MAX_QUEUE=500
MAX_DEPTH=3
MAX_BYTES=2*1024**3
FILE_BYTES=200_000_000
HTML_BYTES=5_000_000
TERMINAL={"complete","complete_with_errors","no_pdf","cancelled","limit"}
ACTIVE={"queued","running","retry","waiting"}

class Refusal(ValueError):pass
class Retry(ValueError):pass
class AdaptivePending(ValueError):pass
class NotFound(ValueError):pass

class TransportBlocked(Refusal):
    def __init__(self,code,host,message,action):
        super().__init__(message)
        self.diagnostic={"code":code,"host":host,"phase":"HTTPS","cause":message,"action":action,"recheck":True}

class TransportRetry(Retry):
    def __init__(self,code,host,message,action):
        super().__init__(message)
        self.diagnostic={"code":code,"host":host,"phase":"HTTPS","cause":message,"action":action,"recheck":True}

def transport_check(result,status,host):
    """Classify the common transport failure once, before choosing another crawler.
    Store bounded fixed explanations, never raw remote stderr or certificates."""
    rc=result.returncode
    if rc in (51,60,77,82,83,90,91):
        err=getattr(result,"stderr",b"")
        if isinstance(err,bytes):err=err.decode("utf-8","replace")
        err=str(err).lower()
        detail="certificate verification failed"
        if "expired" in err:detail="certificate reported expired"
        elif "not yet valid" in err:detail="certificate reported not yet valid"
        elif "subject name" in err or "hostname" in err:detail="certificate hostname verification failed"
        elif "local issuer" in err or "unable to get issuer" in err:detail="issuer/chain not trusted"
        elif rc==77:detail="local CA bundle could not be read"
        raise TransportBlocked("TLS_VERIFY",host,"TLS verification: "+detail+" (curl "+str(rc)+")",
            "Check server clock, system CA bundle, hostname and vendor certificate chain. Correct the cause, then Recheck. Never disable verification.")
    if status in ("","000"):
        labels={5:("DNS","Proxy name resolution failed"),6:("DNS","DNS resolution failed"),
                7:("CONNECT","Connection failed"),28:("TIMEOUT","Connection/response timed out"),
                35:("TLS_HANDSHAKE","TLS handshake failed"),52:("NETWORK","Empty response"),
                55:("NETWORK","Send failed"),56:("NETWORK","Receive failed")}
        if rc in labels:
            code,message=labels[rc]
            raise TransportRetry(code,host,message+" (curl "+str(rc)+")","Check public DNS, route, firewall, TLS or origin availability; bounded retry before manual recheck.")

def resolve_public(host):
    try:ips=sorted({a[4][0] for a in socket.getaddrinfo(host,443,socket.AF_INET,socket.SOCK_STREAM)})
    except socket.gaierror as e:
        failure=TransportRetry("DNS",host,"DNS resolution failed","Check public DNS and hostname; bounded retry before manual recheck.")
        failure.diagnostic["phase"]="DNS"
        raise failure from e
    if not ips or not all(ipaddress.ip_address(ip).is_global for ip in ips):
        raise Refusal("Non-public DNS address; stopped")
    return ips

def diagnostic(j,e,phase=None):
    row=getattr(e,"diagnostic",None)
    if row is None:return
    row=dict(row)
    if phase:row["phase"]=phase
    j["diagnosis"]=row
    a=j.get("analysis")
    if a is not None and a.get("status") in ("pending","legacy_queue","blocked"):
        a.update(status="pending",primary="Transport diagnosis",evidence=[row["cause"],row["phase"]])

def diagnostic_resume(j):
    d=j.get("diagnosis",{})
    return j.get("status")=="paused" and j.get("blocked") is True and d.get("recheck") is True and d.get("code") in {"TLS_VERIFY","DNS","CONNECT","TIMEOUT","TLS_HANDSHAKE","NETWORK"}

def pause_transport(j,e,phase=None):
    diagnostic(j,e,phase)
    if j.get("analysis",{}).get("status")=="pending":j["analysis"]["status"]="blocked"
    j.update(status="paused",blocked=True,error=str(e)[:250],updated=time.time(),current_url="")

class Redirect(Refusal):
    def __init__(self,code,location):
        super().__init__("HTTP "+code+" redirect requires validation")
        self.code=code;self.location=location
class ItemSkipped(ValueError):pass

LEGACY_REDIRECT="Redirect requires explicit final public URL"

def legacy_resume(j):
    return j.get("status")=="paused" and j.get("blocked") is True and j.get("error")==LEGACY_REDIRECT and bool(j.get("queue"))

def auth_target(value):
    u=urlsplit(value)
    path=unquote(u.path).lower()
    if re.search(r"(?:^|[/_.-])(login|logout|signin|signout|signup|register|account|oauth|sso|cart|checkout)(?:$|[/_.-])",path):return True
    if re.search(r"(?:^|&)(rollback_url|return_url|returnurl|redirect_uri|token|password|session|sessionid|auth|code)=",unquote(u.query).lower()):return True
    return False

def record_skip(j,value,reason):
    j["skipped"]=j.get("skipped",0)+1
    rows=j.setdefault("recent_skips",[])
    rows.append({"url":value[:1200],"reason":reason[:200]})
    del rows[:-5]
    print("BULK ITEM SKIPPED",j["id"],reason[:200],value[:1200],flush=True)

def url(value,host=None):
    if not isinstance(value,str) or not 1<=len(value)<=1200 or not value.isascii() or re.search(r"[\x00-\x20\x7f\\]",value):
        raise ValueError("URL must be ASCII HTTPS without whitespace")
    u=urlsplit(value)
    if u.scheme!="https" or not u.hostname or not HOST.fullmatch(u.hostname) or u.netloc!=u.hostname or u.fragment:
        raise ValueError("Only public HTTPS hostnames, without ports, credentials or fragments")
    if u.hostname.rsplit(".",1)[-1] in BLOCKED or (host and u.hostname!=host):
        raise ValueError("Host outside approved public scope")
    if any(x in {".",".."} for x in unquote(u.path).split("/")) or re.search(r"[\x00-\x1f\x7f\\]",unquote(u.path)):
        raise ValueError("Unsafe URL path")
    if u.query:
        if len(u.query)>500:raise ValueError("Query too long")
        pairs=parse_qsl(u.query,keep_blank_values=True,strict_parsing=True,max_num_fields=12)
        def allowed(k,v):
            if len(v)>160 or re.search(r"[\x00-\x1f\x7f\\]",v):return False
            if k.lower() in PUBLIC_QUERY:return True
            # Vendor-specific public catalog selectors, not credentials or URL targets.
            if u.hostname in TYPICAL_CATALOG and u.path.startswith("/ec/do/xagj/") and u.path.endswith(".html"):
                if k=="_cid_":return bool(re.fullmatch(r"[A-Za-z0-9_-]{1,64}",v))
                if k in ("key","usetype"):return bool(re.fullmatch(r"[A-Za-z0-9 _.-]{0,80}",v))
            return intel.allowed_query(u,k,v)
        if not pairs or any(not allowed(k,v) for k,v in pairs):
            raise ValueError("Parameter URL tidak didukung untuk katalog publik (query) — gunakan URL katalog atau PDF publik")
    return u.geturl()

def item_url(value,host,kind):
    """Only the reviewed TYPICAL PDF asset host may extend catalog scope."""
    value=url(value)
    u=urlsplit(value)
    if u.hostname==host:return value
    if host in TYPICAL_CATALOG and kind=="direct" and u.hostname==TYPICAL_ASSET and u.path.startswith("/dwfile/") and u.path.lower().endswith(".pdf") and not u.query:
        return value
    if intel.allowed_asset(u,host,kind):return value
    raise ValueError("Host outside approved public scope")

def clean_brand(value):
    if not isinstance(value,str) or not BRAND.fullmatch(value) or value!=value.strip() or value.casefold() in BLOCKED:
        raise ValueError("Invalid brand; use letters, digits, spaces, underscore or hyphen")
    return value.upper()

def request(data):
    if not isinstance(data,dict) or data.get("confirmed") is not True:raise ValueError("Confirmation required")
    action=data.get("action")
    if action=="bulk_create":
        if set(data)!={"action","url","brand","mode","confirmed"} or data["mode"] not in MODES:
            raise ValueError("Invalid download request")
        return {"action":action,"id":uuid.uuid4().hex,"url":url(data["url"]),"brand":clean_brand(data["brand"]),"mode":data["mode"]}
    if set(data)!={"action","id","confirmed"} or action not in ("bulk_pause","bulk_resume","bulk_cancel") or not isinstance(data["id"],str) or not JOB.fullmatch(data["id"]):
        raise ValueError("Invalid job action")
    return {"action":action,"id":data["id"]}

def inferred_diagnosis(j):
    """Read-only explanation of recorded evidence, never a new network test.
    Inferred diagnoses cannot grant resume permission."""
    if j.get("diagnosis"):return j["diagnosis"]
    status=j.get("status")
    if status not in {"paused","complete_with_errors","no_pdf","limit","retry"}:return None
    error=str(j.get("error",""))
    last=j.get("last_item") or {}
    adapters=j.get("adapter_results",[])
    reasons=[error,str(last.get("reason",""))]+[str(a.get("detail","")) for a in adapters[-16:]]
    combined=" ".join(reasons)
    codes=sorted(set(re.findall(r"\bcurl\s+(\d+)\b",combined)))
    def row(code,phase,cause,action):
        return {"code":code,"host":j.get("host",""),"phase":phase,"cause":cause,"action":action,
                "recheck":False,"source":"recorded_evidence"}
    if status=="paused" and j.get("blocked"):
        if "robots.txt" in error or "Crawl delay" in error:
            return row("ROBOTS_POLICY","Policy","Recorded crawling restriction","Respect robots.txt; seek vendor permission or an independently authorized source.")
        if "Non-public DNS" in error:
            return row("DNS_SCOPE","Policy","Recorded non-public DNS address","Check hostname and public DNS; do not access private addresses.")
        if re.search(r"HTTP (401|403|407|429|451)\b",error):
            return row("ACCESS_POLICY","Policy","Recorded HTTP access/rate restriction","Respect access restrictions; contact vendor or use an authorized source.")
        if re.search(r"redirect|login|account",error,re.I):
            return row("REDIRECT_SCOPE","Policy","Recorded redirect/login restriction","Review the intended public URL and scope; do not bypass login.")
        return row("POLICY_HOLD","Policy","Job blocked by existing policy","Inspect recorded error; do not bypass policy.")
    if codes and set(codes)<= {"51","60","77","82","83","90","91"} and not j.get("pages") and not j.get("files"):
        return row("TLS_VERIFY","HTTPS history","Recorded certificate/CA verification errors (curl "+", ".join(codes)+")","Check clock, CA bundle, hostname and certificate chain. No TLS bypass; create one new authorized job after correction.")
    if j.get("review",0)>0 and status in TERMINAL:
        return row("PDF_REVIEW","Recovery history","PDF review recorded by this job; current recovery status may differ","Check current Recovery Center records; audit and approve eligible candidates, not repeated downloads.")
    if status=="limit":
        return row("DISCOVERY_LIMIT","Discovery","Recorded bounded discovery limit","Inspect report, narrow the authorized catalog scope; Deep remains bounded.")
    if codes and set(codes)&{"5","6","7","28","35","52","55","56"}:
        return row("NETWORK_HISTORY","HTTPS history","Recorded transport errors (curl "+", ".join(codes)+")"+("; HTTP errors also recorded" if re.search(r"HTTP [45]\d\d",combined) else ""),"Check connectivity and origin response; no proof of missing PDFs. Use one authorized job after correction.")
    if status=="paused":return row("OPERATOR_PAUSE","Queue","Job paused without a recorded block","Use ordinary Resume if appropriate.")
    if status=="no_pdf" or (status=="complete_with_errors" and not j.get("files")):
        return row("NO_VERIFIED_DISCOVERY","Discovery","No PDF recorded in this bounded job","Review report and actual vendor download/catalog links. No claim that vendor has no PDFs.")
    return row("ITEM_ERRORS","Execution","Recorded item failures or skips","Review job report and recovery records before repeating.")

def public_job(j,keys):
    result={**{k:j[k] for k in keys if k in j},"remaining":len(j.get("queue",[])),
            "can_resume":j.get("status")=="paused" and (not j.get("blocked") or legacy_resume(j) or diagnostic_resume(j))}
    d=inferred_diagnosis(j)
    if d:result["diagnosis"]=d
    return result

def record_source_candidates(j,parser):
    """Only record actually observed external links; never follow or authorize them."""
    rows=j.setdefault("source_candidates",[])
    for value,kind,*_ in parser.links:
        if len(rows)>=8:break
        try:
            u=urlsplit(value)
            if u.hostname==j["host"] or u.query or u.fragment or auth_target(value):continue
            if kind!="direct" and not re.search(r"manual|download|catalog|support|document|resource|parts",unquote(u.path),re.I):continue
            value=url(value)
            try:item_url(value,j["host"],kind)
            except ValueError:pass
            else:continue
            if not any(x["url"]==value for x in rows):
                rows.append({"url":value,"kind":kind,"observed_on":parser.base,"validation":"unverified_external_link"})
        except (ValueError,TypeError):continue

def public(state):
    keys=("id","brand","url","mode","status","method","pages","files","imported","duplicate","review","failed","bytes","error","updated","blocked","adapter_results","skipped","recent_skips","current_url","last_url","engine","analysis","last_item","report_count","report_error","report_truncated","adapter_deferred","diagnosis","source_candidates","transfer_progress")
    return [public_job(j,keys) for j in sorted(state.get("bulk_jobs",{}).values(),key=lambda j:j.get("updated",0),reverse=True)[:100]]

def enqueue(j,value,kind,depth,name="",model=""):
    try:value=item_url(value,j["host"],kind)
    except (ValueError,TypeError):return
    if value in j["seen"] or any(x["url"]==value for x in j["queue"]):return
    if len(j["queue"])>=MAX_QUEUE or len(j["seen"])>=MAX_PAGES+MAX_FILES+20:
        j["limited"]=True;return
    if kind=="page" and depth>MAX_DEPTH:j["limited"]=True;return
    j["queue"].append({"url":value,"kind":kind,"depth":depth,"tries":0,"name":name[:200],"model":model[:160]})

def submit(p):
    jobs=p.STATE.setdefault("bulk_jobs",{})
    directory=p.CONTROL/"requests"
    for file in sorted(directory.glob("bulk-*.json"))[:1]:
        ident=file.name[5:-5]
        if not JOB.fullmatch(ident):continue
        try:
            fd=os.open(file,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):raise ValueError("Invalid request file")
                raw=f.read(2049)
            if len(raw)>2048:raise ValueError("Request size")
            req=json.loads(raw);action=req["action"]
            if req["id"]!=ident:raise ValueError("Job ID mismatch")
            if action=="bulk_create":
                if set(req)!={"action","id","url","brand","mode"} or req["mode"] not in MODES:raise ValueError("Invalid request")
                seed=url(req["url"]);brand=clean_brand(req["brand"])
                if ident not in jobs:
                    if len(jobs)>=MAX_JOBS or sum(j["status"] not in TERMINAL for j in jobs.values())>=MAX_ACTIVE:raise ValueError("Job limit; cancel paused jobs or archive history via server administrator")
                    if any(j["url"]==seed and j["brand"]==brand and j["status"] not in TERMINAL for j in jobs.values()):raise ValueError("Job already exists")
                    u=urlsplit(seed)
                    j={"id":ident,"url":seed,"host":u.hostname,"brand":brand,"mode":req["mode"],"status":"queued","method":"pending","queue":[],"seen":[],"pages":0,"files":0,"imported":0,"duplicate":0,"review":0,"failed":0,"bytes":0,"updated":time.time(),"error":"","sitemaps":0,"due":0}
                    mode=req["mode"]
                    j["adapters"]=list(DISCOVERY) if mode in ("auto","deep") else [mode] if mode in DISCOVERY else []
                    j["adapter_results"]=[]
                    if mode not in DISCOVERY:enqueue(j,seed,"direct" if mode in ("direct","aria2") or u.path.lower().endswith(".pdf") else "seed",0)
                    jobs[ident]=j
            elif action in ("bulk_pause","bulk_resume","bulk_cancel"):
                if set(req)!={"action","id"}:raise ValueError("Invalid action")
                j=jobs[ident]
                if j["status"] in TERMINAL:raise ValueError("Job already terminal")
                if action=="bulk_pause":j["status"]="paused"
                elif action=="bulk_cancel":
                    j.update(status="cancelled",queue=[]);j.pop("transfer_progress",None)
                else:
                    if j.get("blocked") and not (legacy_resume(j) or diagnostic_resume(j)):raise ValueError("Source refusal requires operator review; cannot resume blocked job")
                    if diagnostic_resume(j):
                        for item in j["queue"]:item["tries"]=0
                        if j.get("analysis",{}).get("status")=="blocked":j["analysis"].update(status="pending",primary="cURL",evidence=[])
                        j.pop("diagnosis",None)
                    if j.get("status")=="paused" and not j.get("blocked"):
                        for item in j["queue"]:
                            if item.get("adaptive"):item["tries"]=0
                    # Only an exact legacy redirect pause can be re-evaluated.
                    # The new worker still enforces robots/DNS/access refusals.
                    j.update(status="queued",blocked=False,due=0,error="")
                j["updated"]=time.time()
            else:raise ValueError("Unknown job action")
            p.STATE["bulk_error"]="";p.save()
        except (ValueError,KeyError,TypeError,OSError) as e:
            p.STATE["bulk_error"]=str(e)[:250];p.save()
        finally:file.unlink(missing_ok=True)

def raw(value,host,target,run,maximum):
    value=url(value,host)
    ips=resolve_public(host)
    args=["curl","--disable","--globoff","--ipv4","--proto","=https","--noproxy","*","--resolve",host+":443:"+ips[0],
          "--user-agent",UA,"--connect-timeout","15","--max-time","900" if maximum>HTML_BYTES else "90",
          "--speed-time","30","--speed-limit","1024","--limit-rate","250K","--max-filesize",str(maximum),
          "--silent","--show-error","--output",str(target),"--write-out","%{http_code}\n%{content_type}\n%{redirect_url}"]
    time.sleep(3)
    target.unlink(missing_ok=True)
    started=time.monotonic()
    r=run(args+[value],910 if maximum>HTML_BYTES else 100)
    if time.monotonic()-started<30 and r.returncode in (16,92) and r.stdout.split(b"\n",1)[0] in (b"000",b"200",b""):
        # Only protocol failure, not access denial or a server response.
        time.sleep(3);target.unlink(missing_ok=True)
        r=run(args+["--http1.1",value],910 if maximum>HTML_BYTES else 100)
    fields=r.stdout.decode("ascii","replace").split("\n",2)
    status=fields[0];ctype=fields[1] if len(fields)>1 else ""
    location=fields[2].strip() if len(fields)>2 else ""
    if status in ("401","403","407","429","451"):raise Refusal("HTTP "+status+"; access/rate restriction")
    if status.startswith("3"):raise Redirect(status,location)
    if status in ("404","410"):raise NotFound("HTTP "+status)
    transport_check(r,status,host)
    if r.returncode or status!="200":raise Retry("HTTP "+status[:3]+" / curl "+str(r.returncode))
    s=target.lstat()
    if not stat.S_ISREG(s.st_mode) or not 0<s.st_size<=maximum:raise Retry("Invalid response size/type")
    return ctype.lower().split(";",1)[0]

def fetch_public(value,host,target,run,maximum,robot):
    """Follow at most three normal redirects on the exact approved host.
    Never send a request to an auth target, unknown host or disallowed path."""
    visited=set()
    for hop in range(4):
        if auth_target(value):raise ItemSkipped("Login/account URL; not requested")
        if value in visited:raise ItemSkipped("Redirect loop")
        visited.add(value)
        if not robot.can_fetch(UA,value):raise Refusal("robots.txt disallows request")
        delay=robot.crawl_delay(UA) or 0
        if delay>30:raise Refusal("Crawl delay exceeds automatic policy")
        time.sleep(max(0,delay-3))
        try:return raw(value,host,target,run,maximum),value
        except Redirect as e:
            if e.code not in ("301","302","303","307","308") or not e.location or len(e.location)>1200:raise ItemSkipped("Unsupported redirect status/target")
            try:
                destination=urljoin(value,e.location)
                if auth_target(destination):raise ItemSkipped("Redirect to login/account; not followed")
                destination=url(destination,host)
            except ItemSkipped:raise
            except ValueError:raise ItemSkipped("Redirect outside approved public URL scope; review required")
            if hop==3:raise ItemSkipped("Redirect hop limit")
            value=destination
    raise ItemSkipped("Redirect hop limit")

def read_robots(host,target,run):
    """Follow bounded exact-host HTTPS robots redirects; malformed policy fails closed."""
    value="https://"+host+"/robots.txt"
    visited=set()
    for hop in range(4):
        if value in visited:raise Refusal("robots.txt redirect loop; review required")
        visited.add(value)
        try:
            ctype=raw(value,host,target,run,500000)
        except Redirect as e:
            if hop==3 or e.code not in ("301","302","303","307","308") or not e.location:
                raise Refusal("robots.txt redirect requires review") from e
            try:
                value=url(urljoin(value,e.location),host)
                if auth_target(value):raise ValueError("Auth target")
            except ValueError as exc:raise Refusal("robots.txt redirect outside public policy scope") from exc
            continue
        data=target.read_bytes()
        if ctype in ("text/html","application/xhtml+xml") or data.lstrip().lower().startswith((b"<!doctype html",b"<html")):
            raise Refusal("robots.txt returned HTML; vendor policy requires review")
        if ctype not in ("text/plain","application/octet-stream",""):
            raise Refusal("robots.txt unexpected content type; review required")
        try:lines=data.decode("utf-8-sig").splitlines()
        except UnicodeError as exc:raise Refusal("robots.txt invalid encoding; review required") from exc
        # Comments and empty files are valid. Reject nonempty non-policy documents.
        records=[line.split("#",1)[0].strip() for line in lines if line.split("#",1)[0].strip()]
        if records and not any(re.match(r"(?i)^(user-agent|sitemap)\s*:",line) for line in records):
            raise Refusal("robots.txt missing policy directives; review required")
        return lines
    raise Refusal("robots.txt redirect limit")

def robots(j,folder,run,host=None):
    host=host or j["host"]
    if _ROBOTS_CACHE is not None and host in _ROBOTS_CACHE:
        stamp,robot=_ROBOTS_CACHE[host]
        if time.monotonic()-stamp<60:return robot
    target=folder/"robots.txt"
    r=RobotFileParser()
    try:
        lines=read_robots(host,target,run)
    except NotFound:r.parse([])
    except (TransportBlocked,TransportRetry) as e:
        e.diagnostic["phase"]="robots.txt / "+e.diagnostic["phase"]
        raise
    else:r.parse(lines)
    if _ROBOTS_CACHE is not None:_ROBOTS_CACHE[host]=(time.monotonic(),r)
    return r

def pdf_path(value):
    return urlsplit(value).path.lower().endswith(".pdf")

def json_pdf_links(base,data):
    """Only explicit document URLs in real JSON responses, never guessed endpoints."""
    if len(data)>HTML_BYTES:return []
    try:root=json.loads(data)
    except (ValueError,RecursionError,UnicodeError):return []
    stack=[(root,0)];links=[];seen=set();nodes=0
    while stack and nodes<10000 and len(links)<MAX_QUEUE:
        obj,depth=stack.pop();nodes+=1
        if depth>16:continue
        if isinstance(obj,dict):stack.extend((v,depth+1) for v in list(obj.values())[:1000])
        elif isinstance(obj,list):stack.extend((v,depth+1) for v in obj[:1000])
        elif isinstance(obj,str) and len(obj)<=1200 and obj==obj.strip():
            if not obj.startswith(("https://","//","/","./","../")) and (":" in obj or not pdf_path(obj)):continue
            try:
                v=urljoin(base,obj)
                if pdf_path(v) and v not in seen and not auth_target(v):
                    links.append((v,"direct",""));seen.add(v)
            except ValueError:continue
    return links

class Links(HTMLParser):
    """Collect document anchors, embedded viewers and explicit download attributes."""
    def __init__(self,base):
        super().__init__();self.base=base;self.links=[];self.in_script=False
    def literal_pdf_links(self,text):
        """Only observed quoted PDF paths; never execute code or guess an endpoint."""
        if len(text)>65536:return
        for match in re.finditer(r"""["']((?:https://|/|\./|\.\./)[^"'<>\\\s]{1,1000}\.pdf(?:\?[^"'<>\\\s]{1,160})?)["']""",text,re.I):
            if len(self.links)>=MAX_QUEUE:return
            try:
                value=urljoin(self.base,match[1])
                if urlsplit(value).scheme=="https" and pdf_path(value) and not auth_target(value):
                    entry=(value,"direct","")
                    if entry not in self.links:self.links.append(entry)
            except ValueError:continue
    def handle_data(self,data):
        if self.in_script:self.literal_pdf_links(data)
    def handle_endtag(self,tag):
        if tag=="script":self.in_script=False
    def handle_starttag(self,tag,attrs):
        if tag=="script":self.in_script=True
        if len(self.links)>=MAX_QUEUE:return
        a=dict(attrs);values=[]
        if a.get("onclick"):self.literal_pdf_links(a["onclick"])
        if tag in ("a","area") and a.get("href"):values.append((a["href"],"anchor"))
        if tag in ("iframe","embed") and a.get("src"):values.append((a["src"],"embed"))
        if tag=="object" and a.get("data"):values.append((a["data"],"embed"))
        for key in ("data-pdf","data-pdf-url","data-download-url","data-file"):
            if a.get(key):values.append((a[key],"document"))
        for raw,source in values:
            if len(self.links)>=MAX_QUEUE:break
            if len(raw)>1200 or raw.startswith(("#","javascript:","data:","blob:","mailto:")):continue
            try:
                value=urljoin(self.base,raw);u=urlsplit(value)
                if u.scheme!="https" or auth_target(value):continue
                path=u.path.lower()
                if pdf_path(value) or "download" in a or (a.get("type") or "").lower()=="application/pdf" or source=="document":
                    self.links.append((value,"direct",a.get("download") or ""))
                elif path.endswith(".xml"):self.links.append((value,"sitemap",""))
                elif source=="anchor" and not re.search(r"\.(zip|rar|7z|exe|bin|jpg|jpeg|png|gif|webp|css|js|svg|mp4|mp3|docx?|xlsx?)$",path):
                    self.links.append((value,"page",""))
            except ValueError:continue

def document_names(p,item,value):
    """Keep meaningful source names, but prefer a useful hint over generic URLs."""
    basename=unquote(Path(urlsplit(value).path).name)
    hint=item.get("name","")
    def useful_pdf(name):
        if not isinstance(name,str) or not name.lower().endswith(".pdf") or re.search(r'[/\\:\x00-\x1f\x7f]',name):return False
        stem=name[:-4].strip().casefold()
        if not stem or stem in {"file","download","document","pdf","attachment","untitled","test"}:return False
        if stem.endswith((".png",".jpg",".jpeg",".gif",".webp",".html",".htm",".php",".aspx",".svg",".zip",".exe")):return False
        return not bool(re.fullmatch(r"\d+|[a-f0-9]{16,}",stem))
    if useful_pdf(basename):name=basename
    elif useful_pdf(hint):name=hint
    else:name=basename or "manual"
    name=p.clean_name(name)
    if not name.lower().endswith(".pdf"):name+=".pdf"
    model=item.get("model") or unquote(Path(urlsplit(value).path).parent.name or "CATALOG")
    if model.lower().endswith((".html",".htm",".php",".aspx")) or model.isdigit():
        # Only a clear alphanumeric model prefix, otherwise CATALOG.
        match=re.match(r"^([A-Za-z]{1,12}[-_]?\d[A-Za-z0-9_-]{0,24})(?=[ ._]|$)",name)
        model=match[1].upper() if match else "CATALOG"
    return p.clean_name(model),name

def discover(j,item,source,ctype,robot,elapsed=0):
    value=item["url"];kind=item["kind"]
    if kind=="direct":raise ValueError("Expected PDF; received other content")
    if item["kind"]=="sitemap" or urlsplit(value).path.lower().endswith(".xml") or ctype in ("application/xml","text/xml"):
        if j["sitemaps"]>=8:j["limited"]=True;return
        data=source.read_text(encoding="utf-8-sig")
        if re.search(r"<!DOCTYPE|<!ENTITY",data,re.I):raise Refusal("Unsafe XML declarations")
        root=ET.fromstring(data);typ=root.tag.split("}")[-1]
        if typ not in ("urlset","sitemapindex"):raise ValueError("Unsupported sitemap format")
        j["method"]="SITEMAP";j["sitemaps"]+=1
        if j.get("engine")==6 and j["analysis"]["status"] in ("pending","legacy_queue"):
            j["analysis"].update(status="observed",kind="sitemap",primary="Sitemap",seconds=round(elapsed,3),evidence=["XML sitemap: "+typ])
        for n in root.iter():
            if n.tag.split("}")[-1]!="loc" or not n.text:continue
            if typ=="sitemapindex":k="sitemap"
            else:k="direct" if urlsplit(n.text.strip()).path.lower().endswith(".pdf") else "page"
            enqueue(j,n.text.strip(),k,item["depth"]+1)
    elif ctype in ("text/html","application/xhtml+xml") or source.read_bytes()[:200].lstrip().lower().startswith((b"<!doctype html",b"<html")):
        j["method"]="HTML_CRAWL"
        html=source.read_text(errors="replace")
        parser=Links(value);parser.feed(html)
        intel.observe(j,parser,html,elapsed)
        record_source_candidates(j,parser)
        model=unquote(Path(urlsplit(value).path.rstrip("/")).name or "CATALOG")
        for link,k,name in sorted(parser.links,key=lambda x:{"direct":0,"sitemap":1,"page":2}[x[1]]):
            enqueue(j,link,k,item["depth"]+1,name,model)
        # Sitemap is an additional discovery method, only same-host and robots-allowed.
        if item["kind"]=="seed":
            for sm in robot.site_maps() or ["https://"+j["host"]+"/sitemap.xml"]:
                enqueue(j,sm,"sitemap",0)
    elif ctype in ("application/json","text/json") or ctype.endswith("+json"):
        j["method"]="JSON_DISCOVERY"
        for link,k,name in json_pdf_links(value,source.read_bytes()):
            enqueue(j,link,k,item["depth"]+1,name,"CATALOG")
    else:raise ValueError("Unsupported non-PDF content")

def pending_adapters(j):
    return bool(j.get("adapters")) and (j["mode"] in ("deep",*DISCOVERY) or (j["mode"]=="auto" and j["imported"]+j["duplicate"]==0))

def completed_status(j):
    if j.get("limited"):return "limit"
    if j["failed"] or j["review"] or j.get("skipped"):return "complete_with_errors"
    return "complete" if j["files"] else "no_pdf"

def finish_item(j,item):
    j.pop("transfer_progress",None)
    j["seen"].append(item["url"]);j["queue"].pop(0)
    j["status"]="queued" if j["queue"] or pending_adapters(j) else completed_status(j)
    j.update(due=0,updated=time.time(),error="",last_url=item["url"],current_url="")

def clear_transfer(p,j,value):
    import download_range as ranges
    try:ranges.clear(p,j,value)
    except (ValueError,OSError) as e:j["error"]="Range cache cleanup requires review: "+str(e)[:160]

def staged_path(p,j,item):
    import download_range as ranges
    return ranges.cache_path(p,j,"complete-v1:"+item["url"])

def restore_staged(p,j,item,import_file):
    """Restore a completed transfer only from the root-owned per-job cache."""
    import download_range as ranges
    root,cache=staged_path(p,j,item)
    if not cache.exists() and not cache.is_symlink():return None
    manifest=cache/"complete.json";pdf=cache/"complete.pdf"
    try:
        ranges.private_dir(root);ranges.private_dir(cache)
        for path in (manifest,pdf):
            st=path.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o077:
                raise ValueError("Unsafe staging file")
        if manifest.stat().st_size>8192:raise ValueError("Oversized staging manifest")
        row=json.loads(manifest.read_text())
        if row["schema"]!=1 or row["url"]!=item["url"] or row["job"]!=j["id"]:raise ValueError("Staging identity mismatch")
        value=item_url(row["final_url"],j["host"],item["kind"])
        if auth_target(value) or not re.fullmatch(r"[0-9a-f]{64}",row["sha"]):raise ValueError("Invalid staging metadata")
        if row["method"] not in ("DIRECT_CURL","ADAPTIVE_RANGE","ARIA2_RANGE","ARIA2_RELAY"):raise ValueError("Invalid staging method")
        if not 0<row["size"]<=FILE_BYTES or pdf.stat().st_size!=row["size"]:raise ValueError("Staging size mismatch")
        source,sha=import_file(pdf,row["sha"])
        if sha!=row["sha"] or source.stat().st_size!=row["size"]:raise ValueError("Staging checksum mismatch")
        return source,value
    except (OSError,ValueError,KeyError,TypeError,p.Busy,p.health.Hold) as e:
        raise Refusal("Completed PDF staging requires review: "+str(e)[:120]) from e

def stage_completed(p,j,item,source,value,sha):
    """Persist complete original before returning Index busy; no public writes."""
    import download_range as ranges
    root,cache=staged_path(p,j,item)
    ranges.private_dir(root)
    if cache.exists() or cache.is_symlink():raise Refusal("Completed staging already exists; review required")
    tmp=Path(tempfile.mkdtemp(prefix=".complete-"+j["id"]+"-",dir=root))
    try:
        dest=tmp/"complete.pdf"
        copied=p.copy_checked(source,dest,sha)
        if copied!=sha:raise ValueError("Staging checksum mismatch")
        dest.chmod(0o600)
        p.atomic(tmp/"complete.json",{"schema":1,"job":j["id"],"url":item["url"],"final_url":value,
                 "sha":sha,"size":dest.stat().st_size,"method":j["method"]})
        # Single root worker; directory rename publishes bytes + manifest together.
        os.rename(tmp,cache)
        p.syncdir(root);p.syncdir(p.VAULT)
    finally:
        if tmp.exists():shutil.rmtree(tmp)

def work(p):
    jobs=p.STATE.setdefault("bulk_jobs",{})
    eligible=[j for j in jobs.values() if j["status"] in ACTIVE and j.get("due",0)<=time.time()]
    if not eligible:return False
    j=min(eligible,key=lambda x:x.get("updated",0))
    v6=intel.prepare(p,j)
    if v6 and j["bytes"]<MAX_BYTES and j["files"]<MAX_FILES and intel.early(p,j):return run_discovery_adapter(p,j)
    if not j["queue"]:
        if v6 and pending_adapters(j) and intel.defer_mirrors(j):
            j.update(status="limit",limited=True,adapter_deferred=list(j["adapters"]),current_url="",error="Auto discovery budget: browser and structured probes yielded no new PDF URLs; use Deep for remaining mirrors",updated=time.time())
            j["adapters"]=[];p.save();return True
        if pending_adapters(j) and (j["bytes"]>=MAX_BYTES or j["files"]>=MAX_FILES):j["limited"]=True
        if pending_adapters(j) and j["bytes"]<MAX_BYTES and j["files"]<MAX_FILES:
            if v6:intel.pick(p,j)
            return run_discovery_adapter(p,j)
        j["status"]=completed_status(j);p.save();return True
    # Prioritize direct PDF discovery over recursive HTML; preserve retries.
    j["queue"].sort(key=intel.priority if v6 else lambda x:0 if x["kind"]=="direct" else 1)
    item=j["queue"][0];value=item["url"];kind=item["kind"]
    # A completed transfer is not additional network usage.
    _,stage_cache=staged_path(p,j,item)
    has_stage=stage_cache.exists() or stage_cache.is_symlink()
    if j["files"]>=MAX_FILES or (j["bytes"]>=MAX_BYTES and not has_stage):
        j.update(status="limit",error="File or byte budget reached",updated=time.time());p.save();return True
    if kind!="direct" and j["pages"]>=MAX_PAGES and not has_stage:
        j["limited"]=True;finish_item(j,item);p.save();return True
    j.update(status="running",method="DIRECT_CURL" if kind=="direct" else "SITEMAP" if kind=="sitemap" else "HTML_CRAWL",current_url=value,updated=time.time());p.save()
    if j.get("transfer_progress",{}).get("url")!=value:j.pop("transfer_progress",None)
    started=time.monotonic();before=j["bytes"];counts={k:j.get(k,0) for k in ("imported","duplicate","review","failed","skipped","pages")}
    outcome="processed";reason=""
    try:
        with p.scratch() as (folder,run,import_file):
            value=item_url(value,j["host"],kind)
            if auth_target(value):raise ItemSkipped("Login/account URL; not requested")
            item_host=urlsplit(value).hostname
            staged=restore_staged(p,j,item,import_file)
            if staged:
                source,value=staged
                ctype="application/pdf";j["method"]="STAGED_PDF"
            else:
                r=robots(j,folder,run,host=item_host) if item_host!=j["host"] else robots(j,folder,run)
                if not r.can_fetch(UA,value):raise Refusal("robots.txt disallows request")
                source=folder/"response.pdf"
            use_aria=False
            if not staged:
                maximum=min(MAX_BYTES-j["bytes"],FILE_BYTES if kind in ("seed","direct") else HTML_BYTES)
                use_aria=item_host==j["host"] and (j["mode"]=="aria2" or (j["mode"] in ("auto","deep") and kind=="direct" and (item["tries"]>=1 or item.get("adaptive"))))
                use_adaptive=use_aria and j["mode"] in ("auto","deep")
                adaptive_result=None
                if use_adaptive:
                    import download_range as ranges
                    item["adaptive"]=True;j["method"]="ADAPTIVE_RANGE";p.save()
                    adaptive_result=ranges.AdaptiveTransfer(p,j,value,folder,run,r).acquire(import_file)
                    if adaptive_result is None:
                        # No usable range on the first probe: preserve legacy fallback.
                        item.pop("adaptive",None);j.pop("transfer_progress",None)
                if adaptive_result is not None:
                    source=adaptive_result["path"];ctype=adaptive_result["type"]
                    j["method"]="ADAPTIVE_RANGE"
                elif use_aria:
                    import download_adapters as adapters
                    try:result=adapters.execute(p,j,"aria2",value,folder,run,r)
                    except (Refusal,NotFound,TransportRetry):raise
                    except (ValueError,OSError,RuntimeError) as e:raise Retry(str(e)) from e
                    source=result["path"];ctype=result["type"];j["method"]="ARIA2_RANGE" if result.get("range_supported") else "ARIA2_RELAY"
                    j.setdefault("adapter_results",[]).append({"tool":"aria2","status":"complete","links":1,"detail":"Verified remote ranges" if result.get("range_supported") else "Origin has no usable strong ETag/range; full relay"})
                else:
                    ctype,value=fetch_public(value,item_host,source,run,maximum,r)
                    j["bytes"]+=source.stat().st_size
            j.pop("diagnosis",None)
            with source.open("rb") as f:is_pdf=f.read(5)==b"%PDF-"
            if is_pdf or ctype=="application/pdf":
                if not use_aria and not staged:j["method"]="DIRECT_CURL"
                if v6 and j["analysis"]["status"] in ("pending","legacy_queue"):j["analysis"].update(status="observed",kind="pdf",primary=j["method"],evidence=["PDF header or MIME observed"],seconds=round(time.monotonic()-started,3))
                model,name=document_names(p,item,value)
                rel=j["brand"]+"/"+model+"/"+name
                sha=p.health.digest(source);key=p.ident(rel,sha)
                try:
                    candidate,_,_=p.health.normalize(source,folder,run)
                    try:status=p.publish_new(rel,candidate)
                    except p.Busy as e:
                        if str(e) not in ("Destination conflict; review required","Baseline path protected","Indexed or processed path protected"):
                            if not staged:stage_completed(p,j,item,source,value,sha)
                            raise
                        p.backup_original(key,source,sha)
                        dst=p.VAULT/"candidates"/(key+".pdf")
                        candidate_sha=p.health.digest(candidate)
                        if not dst.exists():p.copy_checked(candidate,dst,candidate_sha)
                        if p.health.digest(dst)!=candidate_sha:raise RuntimeError("Candidate archive conflict")
                        p.mark(key,rel,"REVIEW","Bulk download destination conflict",backup=True,sha=sha,candidate=True,candidate_sha=candidate_sha,origin="bulk",bulk_job=j["id"],url=value)
                        status="REVIEW"
                    if status!="REVIEW":p.mark(key,rel,status,"Bulk download "+j["id"],origin="bulk",bulk_job=j["id"],url=value)
                    j[{"IMPORTED":"imported","DUPLICATE":"duplicate","REVIEW":"review"}[status]]+=1
                    if status in ("IMPORTED","DUPLICATE"):intel.verified(p,j,item.get("discovered_by"))
                except p.health.Hold as e:
                    reason=str(e)
                    p.backup_original(key,source,sha)
                    p.mark(key,rel,"REVIEW",str(e),backup=True,sha=sha,origin="bulk",bulk_job=j["id"],url=value)
                    if str(e).startswith(("INVALID_HEADER","PDFINFO_FAILED","QPDF_FATAL")) and item["tries"]<2:
                        raise Retry("Downloaded PDF structural failure; retry exact URL")
                    j["review"]+=1
                j["files"]+=1
            else:
                if source.stat().st_size>HTML_BYTES:raise ValueError("HTML/XML response size limit")
                discover(j,{**item,"url":value},source,ctype,r,time.monotonic()-started);j["pages"]+=1
                if v6:intel.pick(p,j)
            finish_item(j,item)
            j.pop("diagnosis",None)
            if use_aria or staged:
                p.save()  # Commit queue advancement before deleting durable transfer.
                clear_transfer(p,j,item["url"])
    except ItemSkipped as e:
        j.pop("diagnosis",None)
        outcome="skipped";reason=str(e)
        if item["url"]==j["url"]:
            j.update(status="paused",blocked=True,error=str(e)[:250],updated=time.time())
        else:
            record_skip(j,item["url"],str(e));finish_item(j,item)
    except AdaptivePending as e:
        outcome="waiting";reason=str(e)
        j.pop("diagnosis",None)
        # Keep the item, its exact identity and cache across timer ticks/restarts.
        item["adaptive"]=True;item["tries"]=0
        j.update(status="waiting",due=time.time()+30,error=str(e)[:250],updated=time.time())
    except TransportBlocked as e:
        outcome="blocked";reason=str(e);pause_transport(j,e)
    except TransportRetry as e:
        outcome="retry";reason=str(e);diagnostic(j,e)
        item["tries"]+=1
        if item["tries"]>=3:
            pause_transport(j,e);outcome="blocked"
        else:j.update(status="retry",due=time.time()+120*2**(item["tries"]-1),error=str(e)[:250],updated=time.time())
    except Refusal as e:
        j.pop("diagnosis",None)
        outcome="blocked";reason=str(e)
        j.update(status="paused",blocked=True,error=str(e)[:250],updated=time.time())
    except NotFound as e:
        j.pop("diagnosis",None)
        outcome="not_found";reason=str(e)
        if kind!="sitemap":j["failed"]+=1
        finish_item(j,item)
    except p.Busy as e:
        outcome="waiting";reason="Index busy"
        j.update(status="waiting",due=time.time()+120,error="Index busy; retry safely",updated=time.time())
    except (Retry,subprocess.SubprocessError,socket.gaierror) as e:
        j.pop("diagnosis",None)
        outcome="retry";reason=str(e)
        item["tries"]+=1
        if item["tries"]>=3:
            if item.get("adaptive"):
                j.update(status="paused",blocked=False,error="Adaptive acquisition stopped after 3 attempts; verified cache retained for Resume",updated=time.time(),current_url="")
            else:
                j["failed"]+=1;finish_item(j,item);j["error"]="Item failed after 3 attempts"
                clear_transfer(p,j,value)
        else:j.update(status="retry",due=time.time()+120*2**(item["tries"]-1),error=str(e)[:250],updated=time.time())
    except (ValueError,ET.ParseError) as e:
        j.pop("diagnosis",None)
        outcome="failed";reason=str(e)
        if item.get("adaptive"):
            j.update(status="paused",blocked=True,error="Adaptive validation requires review: "+str(e)[:150],updated=time.time(),current_url="")
        else:
            j["failed"]+=1;finish_item(j,item);j["error"]="Unsupported item: "+str(e)[:150]
    if v6:
        if outcome=="processed":outcome=next((k for k,n in counts.items() if j.get(k,0)>n),"processed")
        if outcome=="retry" and j.get("failed",0)>counts["failed"]:outcome="failed"
        intel.event(j,item["url"],j["method"],outcome,time.monotonic()-started,j["bytes"]-before,reason)
        intel.report(p,j)
    p.save()
    return True

def run_discovery_adapter(p,j):
    """Fallback only after ordinary discovery, or explicit deep/adapter mode.
    Refusals always stop the job, not trigger a different tool."""
    import download_adapters as adapters
    tool=j["adapters"][0]
    j.update(status="running",method=tool.upper(),current_url=j["url"],updated=time.time());p.save()
    result={"tool":tool,"status":"failed","links":0}
    started=time.monotonic();before=j["bytes"];queued=len(j["queue"])
    try:
        with p.scratch() as (folder,run,_):
            robot=robots(j,folder,run)
            if not robot.can_fetch(UA,j["url"]):raise Refusal("robots.txt disallows request")
            found=adapters.execute(p,j,tool,j["url"],folder,run,robot)
            j.pop("diagnosis",None)
            result.update(status=found["status"],links=len(found["links"]),detail=found.get("detail","")[:250])
            for value in found["links"]:
                n=len(j["queue"]);enqueue(j,value,"direct",0,model=unquote(Path(urlsplit(j["url"]).path.rstrip("/")).name or "CATALOG"))
                if len(j["queue"])>n:j["queue"][-1]["discovered_by"]=tool
    except (TransportBlocked,TransportRetry) as e:
        result.update(status="blocked",detail=str(e)[:180])
        pause_transport(j,e)
        j.setdefault("adapter_results",[]).append(result)
        intel.event(j,j["url"],tool,"blocked",time.monotonic()-started,j["bytes"]-before,str(e));intel.report(p,j)
        p.save();return True
    except Refusal as e:
        j.pop("diagnosis",None)
        result.update(status="blocked",detail=str(e)[:180])
        j.update(status="paused",blocked=True,error=str(e)[:250],updated=time.time())
        j.setdefault("adapter_results",[]).append(result)
        intel.event(j,j["url"],tool,"blocked",time.monotonic()-started,j["bytes"]-before,str(e));intel.report(p,j)
        p.save();return True
    except (ValueError,OSError,RuntimeError,subprocess.SubprocessError) as e:
        result["detail"]=str(e)[:180]
    j["adapters"].pop(0)
    result["new_links"]=max(0,len(j["queue"])-queued)
    intel.learn(p,j,tool,result["new_links"]>0,result["new_links"],time.monotonic()-started)
    intel.event(j,j["url"],tool,result["status"],time.monotonic()-started,j["bytes"]-before,result.get("detail",""));intel.report(p,j)
    j.setdefault("adapter_results",[]).append(result)
    if result["status"] in ("failed","partial"):j["failed"]+=1
    j.update(status="queued" if j["queue"] or pending_adapters(j) else completed_status(j),updated=time.time(),error=result.get("detail","") if result["status"] in ("failed","partial") else "",last_url=j["url"],current_url="")
    p.save();return True

def ready(p):
    return any(j["status"] in ACTIVE and j.get("due",0)<=time.time() for j in p.STATE.get("bulk_jobs",{}).values())

def work_batch(p):
    global _ROBOTS_CACHE
    if not ready(p):return 0
    limit,reason=intel.resource_budget(p)
    p.STATE["bulk_throttle"]={"limit":limit,"reason":reason,"updated":time.time()}
    if not limit:return 0
    _ROBOTS_CACHE={}
    processed=0
    def guarded(current):
        nonlocal processed
        # Recheck pressure and give due recovery the next service invocation.
        if time.time()>=current.STATE.get("recovery_due",float("inf")):return False
        allowed,why=intel.resource_budget(current)
        if not allowed:
            current.STATE["bulk_throttle"]={"limit":0,"reason":why,"updated":time.time()}
            return False
        if processed>=allowed:return False
        result=work(current)
        if result:processed+=1
        return result
    try:return intel.batch(p,guarded,submit,limit=limit,seconds=intel.BATCH_SECONDS if limit>2 else 20)
    finally:_ROBOTS_CACHE=None
