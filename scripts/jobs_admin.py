"""Admin-only management of jobs SQLite (no access to manual index)."""
from contextlib import closing
import base64
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from urllib.parse import urlsplit

ID=re.compile(r"[0-9a-f]{32}")
ACTOR=re.compile(r"[0-9a-f]{64}|global")

def connect():
    raw=os.environ.get("MTK_JOBS_DB","")
    p=Path(raw)
    if not raw or not p.is_absolute() or p.name!="jobs.sqlite" or p.resolve()!=p:
        raise ValueError("Lowongan belum dikonfigurasi")
    for q,kind in ((p,stat.S_ISREG),(p.parent,stat.S_ISDIR)):
        s=q.lstat()
        if not kind(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o077:
            raise ValueError("Penyimpanan lowongan tidak aman")
    c=sqlite3.connect(p.as_uri()+"?mode=rw",uri=True,timeout=2)
    c.row_factory=sqlite3.Row
    return c

def donation_url(v):
    if not isinstance(v,str) or len(v)>500 or re.search(r"[\s\\\x00-\x1f\x7f]",v):
        raise ValueError("Link donasi tidak valid")
    if not v:return ""
    u=urlsplit(v)
    if u.scheme!="https" or not u.hostname or u.username is not None or u.password is not None:
        raise ValueError("Gunakan link donasi HTTPS resmi")
    return v

def handle(action,data):
    if not isinstance(data,dict):raise ValueError("Permintaan tidak valid")
    now=int(time.time()*1000)
    with closing(connect()) as c, c:
        if action=="list":
            if set(data)!={"page"} or type(data["page"]) is not int or not 1<=data["page"]<=10:
                raise ValueError("Halaman tidak valid")
            rows=c.execute("""SELECT id,created,expires,status,company,address,pic,phone,website,title,description,
                             poster IS NOT NULL AS has_poster FROM jobs ORDER BY created DESC,id DESC LIMIT 20 OFFSET ?""",
                             ((data["page"]-1)*20,)).fetchall()
            blocks=c.execute("SELECT actor,kind,until,reason,first_seen,last_seen,hits FROM blocks ORDER BY last_seen DESC LIMIT 100").fetchall()
            setting=c.execute("SELECT value FROM settings WHERE key='donation_url'").fetchone()
            return {"rows":[dict(x) for x in rows],"total":c.execute("SELECT count(*) FROM jobs").fetchone()[0],
                    "active":c.execute("SELECT count(*) FROM jobs WHERE status='active' AND expires>?",(now,)).fetchone()[0],
                    "blocks":[dict(x) for x in blocks],"donation_url":setting[0] if setting else ""}
        if action=="poster":
            if set(data)!={"id"} or not isinstance(data["id"],str) or not ID.fullmatch(data["id"]):
                raise ValueError("Poster tidak valid")
            row=c.execute("SELECT poster FROM jobs WHERE id=?",(data["id"],)).fetchone()
            if not row or not row[0] or len(row[0])>768*1024 or not row[0].startswith(b"\xff\xd8"):
                raise ValueError("Poster tidak tersedia")
            return {"jpeg":base64.b64encode(row[0]).decode("ascii")}
        if action=="manage":
            if set(data)!={"id","action","confirm"} or not isinstance(data["id"],str) or not ID.fullmatch(data["id"]) or data["action"] not in ("hide","show","delete") or data["confirm"] is not True:
                raise ValueError("Konfirmasi pengelolaan diperlukan")
            if data["action"]=="delete":
                result=c.execute("DELETE FROM jobs WHERE id=?",(data["id"],))
            else:
                result=c.execute("UPDATE jobs SET status=? WHERE id=?",("hidden" if data["action"]=="hide" else "active",data["id"]))
            if result.rowcount!=1:raise ValueError("Lowongan tidak ditemukan")
            return {"ok":True}
        if action=="unblock":
            if set(data)!={"actor","confirm"} or not isinstance(data["actor"],str) or not ACTOR.fullmatch(data["actor"]) or data["confirm"] is not True:
                raise ValueError("Konfirmasi buka blokir diperlukan")
            # Keep report history, clear matching counters; global cap cannot be bypassed.
            actor=data["actor"]
            if actor=="global":raise ValueError("Batas global berakhir otomatis")
            row=c.execute("SELECT kind FROM blocks WHERE actor=?",(actor,)).fetchone()
            if not row:raise ValueError("Laporan tidak ditemukan")
            c.execute("UPDATE blocks SET until=? WHERE actor=?",(now,actor))
            if row["kind"]=="ip":c.execute("UPDATE attempts SET ip=\'\' WHERE ip=?",(actor,))
            elif row["kind"]=="browser":c.execute("UPDATE attempts SET browser=\'\' WHERE browser=?",(actor,))
            else:c.execute("DELETE FROM identities WHERE actor=?",(actor,))
            return {"ok":True}
        if action=="donation":
            if set(data)!={"url","confirm"} or data["confirm"] is not True:raise ValueError("Konfirmasi pengaturan diperlukan")
            url=donation_url(data["url"])
            c.execute("INSERT INTO settings(key,value) VALUES('donation_url',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(url,))
            return {"ok":True}
        raise ValueError("Aksi tidak dikenal")
