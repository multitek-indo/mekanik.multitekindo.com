"""V6 bounded planning and batch scheduling. Single authoritative writer.
No network access in scoring or history; all acquisition stays in the v5 relay."""
import time
import re
from urllib.parse import urlsplit,unquote
from pathlib import Path
import json
import os
import stat
import shutil
from functools import lru_cache

VERSION=6
BATCH_ITEMS=8
BATCH_SECONDS=45
RECOVERY_INTERVAL=120
REPORT_LIMIT=1500
PROFILE_PATH=Path("/etc/multitek-download-profiles.json")
METHODS=("httrack","wget","scrapy","playwright")
AUTH_KEYS={"token","password","session","sessionid","auth","code","redirect","redirect_uri","return_url","returnurl","rollback_url","access_token","key","secret"}
# Profiles are intentionally non-secret, reviewed by root, not browser-editable.
@lru_cache(maxsize=1)
def profiles():
    if not PROFILE_PATH.exists():return {}
    fd=os.open(PROFILE_PATH,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022 or st.st_size>65536:raise ValueError("Untrusted vendor profiles")
        data=json.load(f)
    if not isinstance(data,dict) or set(data)!={"schema","vendors"} or data["schema"]!=1 or not isinstance(data["vendors"],dict) or len(data["vendors"])>50:raise ValueError("Invalid vendor profile schema")
    def host(s):return isinstance(s,str) and len(s)<=253 and bool(re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]*",s))
    def prefix(s):return isinstance(s,str) and 1<=len(s)<=200 and s.startswith("/") and not s.startswith("//") and not any(x in s for x in ("..","\\","?","#","%")) and not re.search(r"[\x00-\x20\x7f]",s)
    for h,v in data["vendors"].items():
        if not host(h) or not isinstance(v,dict) or set(v)-{"catalog_prefixes","query_keys","pdf_assets","prefer"}:raise ValueError("Invalid vendor profile")
        paths=v.get("catalog_prefixes",[]);keys=v.get("query_keys",[]);assets=v.get("pdf_assets",{})
        if not isinstance(paths,list) or len(paths)>20 or not all(prefix(x) for x in paths):raise ValueError("Invalid catalog prefix")
        if not isinstance(keys,list) or len(keys)>20 or any(not isinstance(k,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}",k) or k.lower() in AUTH_KEYS for k in keys):raise ValueError("Invalid catalog query key")
        if not isinstance(assets,dict) or len(assets)>5 or any(not host(a) or not isinstance(ps,list) or not 1<=len(ps)<=10 or not all(prefix(x) for x in ps) for a,ps in assets.items()):raise ValueError("Invalid asset profile")
        if v.get("prefer") not in (None,*METHODS):raise ValueError("Invalid preferred adapter")
    return data["vendors"]

def allowed_query(u,k,v):
    p=profiles().get(u.hostname,{})
    return k in p.get("query_keys",[]) and any(u.path.startswith(x) for x in p.get("catalog_prefixes",[])) and bool(re.fullmatch(r"[A-Za-z0-9 _.-]{0,80}",v))

def allowed_asset(u,origin,kind):
    return kind=="direct" and not u.query and u.path.lower().endswith(".pdf") and any(u.path.startswith(x) for x in profiles().get(origin,{}).get("pdf_assets",{}).get(u.hostname,[]))

def priority(item):
    kind=item["kind"]
    if kind=="seed":return (0,0)
    if kind=="direct":return (1,0)
    if kind=="sitemap":return (2,0)
    u=urlsplit(item["url"]);path=unquote(u.path).lower()
    # Catalog/download detail routes are stronger evidence than ordinary product
    # navigation (QIXING report: 100 HTML pages without a PDF).
    document=bool(re.search(r"manual|download|catalog|parts|document|resource|2010_",path+"?"+u.query.lower()))
    low=bool(re.search(r"news|contact|about|career|privacy|terms|video|event|2050_|(?:^|/)join(?:/|$)",path))
    product=bool(re.search(r"product|support|service",path))
    return (3 if document and not low else 6 if low else 4 if product else 5,item.get("depth",0))

def prepare(p,j):
    if p.STATE.get("bulk_engine")!=VERSION:return False
    if j.get("engine")!=VERSION:
        j["engine"]=VERSION
        j["analysis"]={"status":"pending" if not j.get("pages") else "legacy_queue","evidence":[],"primary":"cURL","seconds":0}
        j["early_probe_done"]=False
        j["report_count"]=0
        j["report_start_seen"]=len(j.get("seen",[]))
    return True

def observe(j,parser,html,elapsed):
    if j.get("engine")!=VERSION:return
    a=j["analysis"]
    if a["status"] in ("pending","legacy_queue") or a.get("kind")=="sitemap":
        links=parser.links
        direct=sum(kind=="direct" for _,kind,*_ in links)
        scripts=len(re.findall(r"<script\b",html,re.I))
        dynamic=bool(re.search(r"\b(fetch\s*\(|XMLHttpRequest|axios\b|__NEXT_DATA__|ng-app|data-reactroot|createElement\s*\()",html,re.I) or (scripts and not direct and re.search(r"<tbody\b[^>]*>\s*</tbody>",html,re.I)))
        a.update(status="observed",kind="html",seconds=round(elapsed,3),pdf_links=direct,html_links=len(links),scripts=scripts,dynamic_hint=dynamic,
                 evidence=["PDF links: "+str(direct),"HTML links: "+str(len(links)),"Script tags: "+str(scripts),"Dynamic markers: "+str(dynamic)],
                 primary="cURL" if direct else "Playwright" if dynamic else "HTML / sitemap")

def pick(p,j):
    """Preference is evidence, not permission. Existing explicit modes win."""
    if j["mode"] not in ("auto","deep") or not j.get("adapters"):return
    a=j["analysis"];preferred=None
    # A script-bearing empty HTML response is a weak rendering hypothesis, not proof.
    empty_script=bool(a.get("scripts") and not a.get("html_links") and not a.get("pdf_links"))
    if (a.get("dynamic_hint") or empty_script) and not a.get("pdf_links") and "playwright" in j["adapters"]:preferred="playwright"
    else:
        row=p.STATE.get("bulk_knowledge",{}).get(j["host"],{})
        candidates=[(m,(v.get("verified",0)/max(1,v.get("new_links",0)),v.get("success",0)/max(1,v.get("attempts",0)),v.get("new_links",0)/max(1,v.get("seconds",0)),v.get("success",0))) for m,v in row.get("methods",{}).items() if m in j["adapters"] and time.time()-v.get("updated",0)<30*86400 and v.get("success",0)>0]
        if candidates:preferred=max(candidates,key=lambda v:v[1])[0]
        elif profiles().get(j["host"],{}).get("prefer") in j["adapters"]:preferred=profiles()[j["host"]]["prefer"]
        elif a.get("html_links",0)>=20 or a.get("dynamic_hint"):preferred="scrapy"
    if preferred in j["adapters"]:
        j["adapters"].remove(preferred);j["adapters"].insert(0,preferred)
        a["preferred_adapter"]=preferred

def early(p,j):
    if j.get("engine")!=VERSION or j.get("early_probe_done") or j["mode"] not in ("auto","deep") or not j.get("adapters") or not j.get("pages") or j["imported"]+j["duplicate"] or any(x["kind"] in ("seed","direct") for x in j["queue"]):return False
    a=j["analysis"]
    # Prefer early JS probe on positive evidence; otherwise sample at most
    # two ordinary pages before trying the highest ranked discovery adapter.
    if a.get("status")!="observed" or a.get("kind")!="html":return False
    empty_script=bool(a.get("scripts") and not a.get("html_links") and not a.get("pdf_links"))
    if not (a.get("dynamic_hint") or empty_script) and j["pages"]<2:return False
    pick(p,j)
    j["early_probe_done"]=True
    return True

def learn(p,j,method,success,links=0,seconds=0):
    if j.get("engine")!=VERSION:return
    db=p.STATE.setdefault("bulk_knowledge",{})
    if j["host"] not in db and len(db)>=100:
        oldest=min(db,key=lambda k:db[k].get("updated",0));del db[oldest]
    now=time.time();row=db.setdefault(j["host"],{"methods":{}})
    m=row["methods"].setdefault(method,{"success":0,"attempts":0})
    if now-m.get("updated",0)>30*86400:m.update(success=0,attempts=0,new_links=0,seconds=0,verified=0)
    m["attempts"]+=1;m["success"]+=int(bool(success));m["new_links"]=m.get("new_links",0)+max(0,links);m["seconds"]=m.get("seconds",0)+max(0,seconds);m["updated"]=now;row["updated"]=now

def verified(p,j,method):
    if j.get("engine")!=VERSION or method not in METHODS:return
    row=p.STATE.get("bulk_knowledge",{}).get(j["host"],{}).get("methods",{}).get(method)
    if row and time.time()-row.get("updated",0)<30*86400:
        row["verified"]=row.get("verified",0)+1

def defer_mirrors(j):
    """Auto may stop redundant mirrors after two successful empty probes.
    Deep and explicit modes still try all requested tools. Never claim coverage."""
    if j["mode"]!="auto" or j.get("queue") or not j.get("adapters"):return False
    if not set(j["adapters"])<= {"httrack","wget"}:return False
    empty={r["tool"] for r in j.get("adapter_results",[]) if r.get("status")=="complete" and r.get("new_links")==0}
    return {"playwright","scrapy"}<=empty

def event(j,value,method,outcome,seconds,byte_delta,reason=""):
    if j.get("engine")!=VERSION:return
    j["report_count"]=j.get("report_count",0)+1
    row={"url":value[:1200],"method":method[:40],"outcome":outcome[:40],"seconds":round(max(0,seconds),3),"bytes":max(0,byte_delta),"reason":reason[:250],"at":time.time(),"seq":j["report_count"]}
    j["last_item"]=row

def report(p,j):
    if j.get("engine")!=VERSION or not j.get("last_item"):return
    # Keep large report history outside state.json to avoid rewriting every
    # historical event on each queue checkpoint. Report failure is advisory.
    root=p.CONTROL/"bulk-reports"
    try:
        p.trusted_dir(root)
        import grp
        path=root/(j["id"]+".json")
        rows=[]
        if path.exists():
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as f:
                st=os.fstat(f.fileno())
                if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022 or st.st_size>4*1024**2:raise ValueError("Unsafe bulk report")
                rows=json.load(f)["events"]
        row=j["last_item"]
        if not rows or rows[-1]["seq"]<row["seq"]:
            if len(rows)<REPORT_LIMIT:rows.append(row)
            else:j["report_truncated"]=True
        p.atomic(path,{"id":j["id"],"engine":VERSION,"brand":j["brand"],"start_seen":j.get("report_start_seen",0),"truncated":j.get("report_truncated",False),"events":rows,"analysis":j["analysis"],"pending_at_last_event":[{"url":x["url"],"kind":x["kind"],"tries":x.get("tries",0)} for x in j.get("queue",[])[:500]]},0o640,grp.getgrnam("mekanik").gr_gid)
        j.pop("report_error",None)
    except (OSError,ValueError,KeyError,TypeError,RuntimeError) as e:
        j["report_error"]="Report unavailable: "+type(e).__name__

def batch(p,work,submit,*,limit=BATCH_ITEMS,seconds=BATCH_SECONDS):
    """Soft wall-clock budget between items; never interrupt publication.
    One long transfer may exceed this budget. Check admin controls between items."""
    started=time.monotonic();done=0
    while done<limit and (done==0 or time.monotonic()-started<seconds):
        if done:submit(p)
        if not work(p):break
        done+=1
    return done

def resource_budget(p):
    """Conservative host guard: do not start another bulk item under pressure.
    Existing systemd CPU/memory limits still apply. No change to OCR settings."""
    try:
        info={line.split(":",1)[0]:int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line and len(line.split())>=2}
        if info.get("MemAvailable",0)<1024*1024:return 0,"Available RAM below 1 GiB"
        if shutil.disk_usage("/var/tmp").free<1024**3 or shutil.disk_usage(p.VAULT).free<2*1024**3:return 0,"Insufficient staging space"
        cpus=max(1,len(os.sched_getaffinity(0)))
        if os.getloadavg()[0]>=cpus:return 0,"Host load above CPU capacity"
        job=p.read(p.DB/"incremental-job.json",{})
        if job.get("status") not in ("idle","published","discarded","failed",None):return 2,"Incremental batch active"
        if os.getloadavg()[0]>=0.7*cpus:return 2,"Host load elevated"
        return BATCH_ITEMS,"Normal"
    except (OSError,ValueError,TypeError,KeyError):return 0,"Resource telemetry unavailable"
