"""Private manual lead register. No automatic customer tracking or messaging."""
from contextlib import closing
from datetime import date, datetime, timezone
import re
import sqlite3
import uuid

STATUSES=("new","contacted","quotation","won","lost")
KINDS=("repair","manual","software","consultation","other")
SOURCES=("library","reader","errors","parameters","software","repair","manual","consultation","assistant","referral","other")
FIELDS={"company":120,"machine":160,"need":500,"note":500,"kind":30,"source":30,"status":30,"followup":10}
ID=re.compile(r"[a-f0-9]{32}")
SCHEMA="""CREATE TABLE IF NOT EXISTS leads(
 id TEXT PRIMARY KEY, company TEXT NOT NULL, machine TEXT NOT NULL,
 need TEXT NOT NULL, note TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL,
 status TEXT NOT NULL, followup TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL
); CREATE INDEX IF NOT EXISTS lead_status ON leads(status,followup);"""

def clean(data):
    if not isinstance(data,dict) or set(data)!=set(FIELDS):
        raise ValueError("Kolom lead tidak sesuai")
    out={}
    for k,limit in FIELDS.items():
        v=data[k]
        if not isinstance(v,str) or len(v)>limit or any(ord(ch)<32 and ch not in "\n\t" for ch in v):
            raise ValueError("Kolom tidak valid: "+k)
        out[k]=v.strip()
    if not out["need"] or not (out["company"] or out["machine"]):
        raise ValueError("Isi kebutuhan dan perusahaan atau mesin")
    if out["kind"] not in KINDS or out["source"] not in SOURCES or out["status"] not in STATUSES:
        raise ValueError("Kategori lead tidak valid")
    if out["followup"]:
        if date.fromisoformat(out["followup"]).isoformat()!=out["followup"]:
            raise ValueError("Tanggal follow-up tidak valid")
    return out

def handle(file,action,data):
    if not isinstance(data,dict):
        raise ValueError("Permintaan tidak valid")
    if action=="list":
        if set(data)!={"status","offset"} or data["status"] not in ("",*STATUSES) or type(data["offset"])!=int or not 0<=data["offset"]<=1000000:
            raise ValueError("Filter tidak valid")
        if not file.is_file():
            return {"rows":[],"total":0,"counts":{}}
        with closing(sqlite3.connect(file.resolve().as_uri()+"?mode=ro",uri=True,timeout=2)) as c:
            c.row_factory=sqlite3.Row
            counts={r[0]:r[1] for r in c.execute("SELECT status,count(*) FROM leads GROUP BY status")}
            total=sum(counts.values()) if not data["status"] else counts.get(data["status"],0)
            rows=[dict(r) for r in c.execute("""SELECT * FROM leads WHERE (?='' OR status=?)
                ORDER BY CASE WHEN status IN ('won','lost') THEN 1 ELSE 0 END,
                CASE WHEN followup='' THEN 1 ELSE 0 END,followup,updated DESC LIMIT 50 OFFSET ?""",
                (data["status"],data["status"],data["offset"]))]
        return {"rows":rows,"total":total,"counts":counts}
    if action not in ("save","delete"):
        raise ValueError("Aksi tidak valid")
    if set(data)!=( {"id","updated","fields"} if action=="save" else {"id","updated","confirmed"} ):
        raise ValueError("Permintaan tidak valid")
    ident,version=data["id"],data["updated"]
    if not isinstance(ident,str) or (ident and not ID.fullmatch(ident)) or not isinstance(version,str) or len(version)>50:
        raise ValueError("ID lead tidak valid")
    if action=="save":
        fields=clean(data["fields"])
        if not ident and version:
            raise ValueError("Versi lead baru tidak valid")
    elif not ident or data["confirmed"] is not True:
        raise ValueError("Konfirmasi penghapusan diperlukan")
    stamp=datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(file,timeout=3)) as c:
        c.executescript(SCHEMA)
        with c:
            if action=="delete":
                cur=c.execute("DELETE FROM leads WHERE id=? AND updated=?",(ident,version))
            elif not ident:
                ident=uuid.uuid4().hex
                cur=c.execute("INSERT INTO leads VALUES(?,?,?,?,?,?,?,?,?,?,?)",(ident,*(fields[k] for k in FIELDS),stamp,stamp))
            else:
                cur=c.execute("UPDATE leads SET company=?,machine=?,need=?,note=?,kind=?,source=?,status=?,followup=?,updated=? WHERE id=? AND updated=?",(*(fields[k] for k in FIELDS),stamp,ident,version))
            if cur.rowcount!=1:
                raise ValueError("Lead telah berubah atau tidak ditemukan; muat ulang")
    return {"saved":action=="save","deleted":action=="delete","id":ident}
