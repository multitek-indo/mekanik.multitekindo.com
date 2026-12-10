"""Read-only bounded operational summaries, private admin only."""
import json
import os
from pathlib import Path
import re
import threading
import time

CACHE=Path("/var/cache/multitek-mechanic-render")
LIMIT=50000
LOG_TAIL=65536
_guard=threading.Lock()
_last={}

def tail(path):
    with path.open("rb") as f:
        size=f.seek(0,os.SEEK_END)
        f.seek(max(0,size-LOG_TAIL))
        raw=f.read(LOG_TAIL)
    if size>LOG_TAIL:
        raw=raw.partition(b"\n")[2]
    return raw.decode("utf-8",errors="replace")

def count_files(root,kind):
    count=size=seen=0
    if not root.is_dir() or root.is_symlink():
        return {"available":False}
    def onerror(exc):raise exc
    for folder,dirs,files in os.walk(root,followlinks=False,onerror=onerror):
        dirs[:]=[] if kind=="cache" else [d for d in dirs if not d.startswith(".") and d!="hts-cache"]
        seen+=len(dirs)+len(files)
        if seen>LIMIT:
            return {"available":True,"limited":True}
        for name in files:
            if not (re.fullmatch(r"[a-f0-9]{64}\.bin",name) if kind=="cache" else name.lower().endswith(".pdf")):
                continue
            p=Path(folder)/name
            try:
                if p.is_symlink() or not p.is_file():continue
                size+=p.stat().st_size
                count+=1
            except FileNotFoundError:
                continue
    return {"available":True,"count":count,"bytes":size}

def jack_status(base):
    out=count_files(base/"files","pdf")
    log=base/"run.log"
    out.update(state="unknown",model=None,total=None)
    if not log.is_file():return out
    out["available"]=True
    out["log_updated"]=int(log.stat().st_mtime)
    raw=tail(log)
    matches=list(re.finditer(r"^\[(\d+)/(\d+)\] (.{1,200})$",raw,re.M))
    if matches:
        m=matches[-1];out.update(model=int(m[1]),total=int(m[2]),model_name=m[3])
    # An old summary.json may survive a restarted download. Only use current run's
    # final SUMMARY line, not the existence of the summary file alone.
    lines=[line for line in raw.splitlines() if line.strip()]
    if lines and (lines[-1].startswith("SUMMARY ") or lines[-1]=="Original PDFs and production index unchanged."):
        summaries=[line for line in lines if line.startswith("SUMMARY ")]
        if summaries:
            try:
                d=json.loads(summaries[-1][8:])
                keys=("existing_valid","recovery_valid","downloaded","failed","catalog_error","collision","stopped")
                out["summary"]={k:d.get(k,0) for k in keys if type(d.get(k,0)) is int and d.get(k,0)>=0}
                out["state"]="finished_with_issues" if any(out["summary"].get(k,0) for k in ("failed","catalog_error","collision","stopped")) else "finished"
            except (ValueError,AttributeError):pass
    if out["state"]=="unknown":
        out["state"]="recent_log" if time.time()-out["log_updated"]<120 else "stale_log"
    return out

def prerender_status(cache):
    p=cache/"prerender-status.json"
    if p.is_symlink() or not p.is_file():
        return {"available":False}
    with p.open("rb") as f:
        raw=f.read(4097)
    if len(raw)>4096:
        return {"available":False}
    d=json.loads(raw)
    if not isinstance(d,dict) or d.get("state") not in ("standby","disabled","running","paused","complete","stopped"):
        return {"available":False}
    stamp=d.get("updated_at")
    if type(stamp) is not int or not 0<=time.time()-stamp<=90:
        return {"available":False,"stale":True}
    out={"available":True,"state":d["state"],"updated_at":stamp}
    reason=d.get("reason")
    if isinstance(reason,str) and re.fullmatch(r"[a-z_]{1,60}",reason):
        out["reason"]=reason
    for k in ("processed","total","written","cached","skipped","errors"):
        v=d.get(k)
        if type(v) is int and 0<=v<=1000000:
            out[k]=v
    return out

def collect(mount,cache=CACHE):
    base=mount/"httrack-recovery"
    out={}
    for key,fn in (("jack",lambda:jack_status(base/"JACK-api")),
                   ("juki",lambda:count_files(base/"JUKI-httrack","pdf")),
                   ("cache",lambda:count_files(cache,"cache")),
                   ("prerender",lambda:prerender_status(cache))):
        try:out[key]=fn()
        except (OSError,ValueError):out[key]={"available":False}
    out["sampled_at"]=int(time.time())
    return out

def snapshot(mount,cache=CACHE):
    # Avoid repeated directory walks at each browser refresh. No network calls.
    key=(str(mount),str(cache))
    with _guard:
        old=_last.get(key)
        now=time.monotonic()
        if old and now-old[0]<20:return old[1]
        data=collect(mount,cache)
        _last.clear();_last[key]=(now,data)
        return data
