"""Read aggregate analytics only; labels contain no raw free-text search."""
from contextlib import closing
from datetime import datetime, timedelta
import os
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

def report(file,live):
    if not file.is_file():
        return {"available":False}
    today=datetime.now(ZoneInfo("Asia/Jakarta")).date()
    with closing(sqlite3.connect(file.resolve().as_uri()+"?mode=ro",uri=True,timeout=.2)) as c:
        periods={}
        for days in (1,7,30):
            start=(today-timedelta(days=days-1)).isoformat()
            periods[str(days)]={k:n for k,n in c.execute("SELECT kind,sum(n) FROM counts WHERE day>=? AND day<=? AND kind IN ('page','manual','technical','no_result','whatsapp','company','youtube','share','service_panel','assistant') GROUP BY kind",(start,today.isoformat()))}
        start=(today-timedelta(days=29)).isoformat()
        top={}
        for kind in ("manual","brand","model","code","no_result_code","lead_source","security"):
            top[kind]=[{"label":label,"count":n} for label,n in c.execute("SELECT label,sum(n) AS n FROM counts WHERE day>=? AND day<=? AND kind=? GROUP BY label ORDER BY n DESC,label LIMIT 10",(start,today.isoformat(),kind))]
    if live.is_file():
        with closing(sqlite3.connect(live.resolve().as_uri()+"?mode=ro",uri=True,timeout=.2)) as c:
            for row in top["manual"]:
                doc=c.execute("SELECT title,brand,model FROM docs WHERE id=?",(row["label"],)).fetchone()
                row["label"]=" · ".join(x for x in doc if x) if doc else "Dokumen tidak tersedia"
    return {"available":True,"periods":periods,"top":top}
