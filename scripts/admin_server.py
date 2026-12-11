#!/usr/bin/env python3
"""Private loopback-only admin service. No arbitrary paths or shell commands."""
import base64
from contextlib import closing
from datetime import datetime, timezone
import fcntl
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import threading

import manual_index as m
import bulk_index as bulk
from admin_credentials import Credentials
import technical_tables as tables
import technical_reviews as reviews

MOUNT = Path("/home/office.multititekindo.com")
DATA = Path(os.environ.get("MTK_DATA_ROOT",str(MOUNT/"mechanic-hub-data")))
LIVE = Path(os.environ.get("MTK_INDEX_DB",str(DATA/"database/manuals.sqlite")))
STAGE = DATA/"database/full-ocr-stage.sqlite"
WORK = STAGE.with_name(STAGE.name+".work.sqlite")
MANIFEST = DATA/"inventory/full-approved.json"
REPORT = DATA/"logs/full-index.json"
HTML = Path(__file__).resolve().parent.parent/"admin/index.html"
PORT = 8081
ACTION = threading.Lock()

def read_db(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=.5)

def totals(c):
    docs,pages,missing=c.execute("SELECT count(*),coalesce(sum(pages),0),coalesce(sum(missing),0) FROM docs").fetchone()
    return {"documents":docs,"pages":pages,"missing":missing}

def db_status(path):
    if not path.is_file():
        return {"exists":False}
    try:
        with closing(read_db(path)) as c:
            out=totals(c)
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='bulk_done'").fetchone():
                out["completed"]=c.execute("SELECT count(*) FROM bulk_done").fetchone()[0]
                out["duplicates"]=c.execute("SELECT count(*) FROM bulk_done WHERE status='duplicate'").fetchone()[0]
            return {"exists":True,"bytes":path.stat().st_size,**out}
    except (OSError,sqlite3.Error):
        return {"exists":True,"busy":True}

def manifest_info(path):
    raw=path.read_bytes()
    data=json.loads(raw)
    if data.get("schema")!=1 or not isinstance(data.get("documents"),list):
        raise ValueError("Invalid approval manifest")
    rows=[x for x in data["documents"] if x.get("approved") is True]
    if not rows or len({x["path"] for x in rows})!=len(rows):
        raise ValueError("Empty or duplicate approval manifest")
    return rows,hashlib.sha256(raw).hexdigest()

def ready_report():
    try:
        d=json.loads(REPORT.read_text())
        return bool(d.get("ready") is True and d.get("failures")==[]),d
    except (OSError,ValueError):
        return False,{}

def storage_guard():
    if not MOUNT.is_mount():
        raise ValueError("Storage not mounted")
    if not DATA.resolve().is_relative_to(MOUNT.resolve()) or LIVE.resolve()!= (DATA/"database/manuals.sqlite").resolve():
        raise ValueError("Unexpected data configuration")
    for p in (DATA/"database",DATA/"backup"):
        if not p.is_dir() or p.resolve().parent!=DATA.resolve() or p.stat().st_dev!=MOUNT.stat().st_dev:
            raise ValueError("Invalid storage directory")

def status():
    mounted=MOUNT.is_mount()
    ram={}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key,_,value=line.partition(":")
        if key in ("MemTotal","MemAvailable","SwapTotal","SwapFree"):
            ram[key]=int(value.split()[0])*1024
    cpu=os.getloadavg()
    try:
        service=subprocess.run(["systemctl","is-active","multitek-mechanic-hub"],capture_output=True,text=True,timeout=2).stdout.strip()
    except (OSError,subprocess.SubprocessError):
        service="unknown"
    out={"mounted":mounted,"cpu_count":os.cpu_count(),"load":cpu,"ram":ram,"service":service,
         "live":{},"stage":{},"work":{},"target":None,"report_ready":False,"backups":[],"action_busy":ACTION.locked()}
    if not mounted:
        return out
    disk=shutil.disk_usage(MOUNT)
    out["disk"]={"total":disk.total,"used":disk.used,"free":disk.free}
    out.update(live=db_status(LIVE),stage=db_status(STAGE),work=db_status(WORK),
               incremental_stage=db_status(LIVE.with_name("incremental-stage.sqlite")))
    import operations_monitor
    out["operations"]=operations_monitor.snapshot(MOUNT)
    try:
        rows,_=manifest_info(MANIFEST)
        out["target"]=len(rows)
    except (OSError,ValueError,KeyError,TypeError):
        pass
    out["report_ready"]=ready_report()[0]
    try:
        import analytics_report
        out["analytics"]=analytics_report.report(Path(os.environ.get("MTK_ANALYTICS_DB","/var/lib/multitek-mechanic-analytics/events.sqlite")),LIVE)
    except (OSError,sqlite3.Error,ValueError):
        out["analytics"]={"available":False}
    try:
        import incremental
        out["incremental"]=incremental.state()
        import admin_workflow
        pending=admin_workflow.pending_candidates()
        out["incremental_candidates"]=pending[:50]
        out["incremental_pending_count"]=len(pending)
    except (OSError,ValueError,TypeError,KeyError):
        out["incremental"]={"status":"unavailable"}
        out["incremental_candidates"]=[]
        out["incremental_pending_count"]=None
    try:
        scan=json.loads((DATA/"inventory/maintenance-scan.json").read_text())
        out["maintenance_scan"]={k:scan[k] for k in ("scanned_at","candidates","pending_baseline","counts")}
        out["maintenance_scan"]["sample"]=scan.get("documents",[])[:20]
    except (OSError,ValueError,KeyError,TypeError):
        out["maintenance_scan"]=None
    try:
        import auto_index_review
        out["auto_index"]=auto_index_review.summary()
    except (OSError,ValueError,KeyError,TypeError):
        out["auto_index"]={"enabled":os.environ.get("MTK_AUTO_INDEX")=="1","error":"Failure report unavailable"}
    out["scheduled_backups"]=sorted(p.name for p in (DATA/"backup/scheduled").glob("????-??-??") if p.is_dir() and (p/"manifest.json").is_file())[-7:]
    import backup_recovery as recovery
    try:
        out["backup_info"]=recovery.listing(DATA/"backup")
        out["backups"]=out["backup_info"]["items"]
    except OSError:
        out["backup_info"]=None
    return out

def copy_snapshot(source,destination):
    """Create consistent SQLite snapshot and verify before returning."""
    fd,name=tempfile.mkstemp(prefix=".admin-",suffix=".sqlite",dir=destination.parent)
    os.close(fd)
    tmp=Path(name)
    try:
        with closing(read_db(source)) as src, closing(sqlite3.connect(tmp)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA quick_check").fetchone()[0]!="ok":
                raise ValueError("Snapshot integrity check failed")
            dst.commit()
        tmp.chmod(0o600)
        with tmp.open("rb") as stream:
            os.fsync(stream.fileno())
        os.replace(tmp,destination)
        fd=os.open(destination.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        tmp.unlink(missing_ok=True)

def backup_live(preserve=()):
    storage_guard()
    if not LIVE.is_file():
        raise ValueError("Production database unavailable")
    import backup_recovery as recovery
    if shutil.disk_usage(DATA/"backup").free < LIVE.stat().st_size + recovery.RESERVE:
        raise ValueError("Ruang penyimpanan tidak cukup untuk cadangan.")
    stamp=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    backup=DATA/"backup"/("manuals-"+stamp+".sqlite")
    copy_snapshot(LIVE,backup)
    try:
        recovery.prune(DATA/"backup",(*preserve,backup.name))
    except OSError as e:
        print("Backup retention deferred:",type(e).__name__,flush=True)
    return backup.name

def validate_stage():
    storage_guard()
    if WORK.exists() or not STAGE.is_file():
        raise ValueError("Indexing not finished")
    ok,report=ready_report()
    if not ok:
        raise ValueError("Successful indexing report required")
    rows,fingerprint=manifest_info(MANIFEST)
    approved={x["path"]:x for x in rows}
    root=m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
    with closing(read_db(STAGE)) as c:
        meta=dict(c.execute("SELECT key,value FROM bulk_meta"))
        if meta.get("manifest_sha256")!=fingerprint or meta.get("root")!=str(root):
            raise ValueError("Stage does not match approval or source root")
        done=bulk.checked_done(c,root)
        if set(done)!=set(approved) or report.get("completed")!=len(approved) or report.get("approved")!=len(approved):
            raise ValueError("Approval coverage mismatch")
        counts=totals(c)
        if not counts["documents"] or any(counts[k]!=report.get(r) for k,r in (("documents","documents"),("pages","pages"),("missing","missing_or_partial_pages"))):
            raise ValueError("Stage counts do not match report")
        for rel,sha in c.execute("SELECT rel,sha FROM docs"):
            if rel not in approved or sha!=approved[rel].get("sha256"):
                raise ValueError("Stage contains unapproved source")
        if c.execute("PRAGMA quick_check").fetchone()[0]!="ok":
            raise ValueError("Stage integrity check failed")
        if LIVE.exists():
            with closing(read_db(LIVE)) as live:
                old=set(live.execute("SELECT id,sha FROM docs"))
            new=set(c.execute("SELECT id,sha FROM docs"))
            if not old.issubset(new):
                raise ValueError("Stage would remove or replace existing public documents")
    return counts

def perform(action):
    if not ACTION.acquire(blocking=False):
        raise ValueError("Another admin action is running")
    try:
        storage_guard()
        with (DATA/"database/.bulk-index.lock").open("a+b") as lock:
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Bulk indexer is running; retry after completion")
            if action=="backup":
                return {"backup":backup_live()}
            if action=="publish":
                counts=validate_stage()
                backup=backup_live()
                # Production is immutable to the public server. Do not replace
                # a database that has external journal/WAL files.
                if any(Path(str(LIVE)+s).exists() for s in ("-wal","-shm","-journal")):
                    raise ValueError("Production has active SQLite sidecars")
                copy_snapshot(STAGE,LIVE)
                return {"backup":backup,**counts}
            raise ValueError("Unknown action")
    finally:
        ACTION.release()

def perform_restore(payload):
    """Restore only the portal index; never restore credentials or execute OS commands."""
    import incremental as inc
    import restricted_access as access
    import backup_recovery as recovery
    if not isinstance(payload,dict) or set(payload)!={"confirm","backup"} or payload["confirm"]!="RESTORE":
        raise ValueError("Konfirmasi pemulihan diperlukan.")
    if not ACTION.acquire(blocking=False):
        raise ValueError("Tindakan lain sedang berjalan.")
    try:
        storage_guard()
        with inc.lock(LIVE.parent/".incremental.lock"),inc.lock(LIVE.parent/".bulk-index.lock"),access.LOCK:
            job=inc.state()
            if job["status"] not in ("idle","published","discarded","failed") or WORK.exists() or LIVE.with_name("incremental-stage.sqlite").exists():
                raise ValueError("Selesaikan pekerjaan dokumen sebelum memulihkan cadangan.")
            if not LIVE.is_file() or any(Path(str(LIVE)+x).exists() for x in ("-wal","-shm","-journal")):
                raise ValueError("Data aktif tidak siap untuk pemulihan; hubungi teknisi.")
            policy=LIVE.with_name("document-access.json")
            if not policy.is_file():
                raise ValueError("Aturan perlindungan tidak tersedia.")
            access.load(policy,access.EMPTY)
            source=recovery.select(DATA/"backup",payload["backup"])
            root=m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
            approved,fingerprint=manifest_info(MANIFEST)
            counts=recovery.validate(source,root,approved,fingerprint)
            if shutil.disk_usage(DATA/"backup").free < LIVE.stat().st_size+source.stat().st_size+recovery.RESERVE:
                raise ValueError("Ruang penyimpanan tidak cukup untuk cadangan pengaman dan pemulihan.")
            # Keep selected source even when making a new backup triggers retention.
            safety=backup_live(preserve=(source.name,) if source.parent==DATA/"backup" else ())
            copy_snapshot(source,LIVE)
            # Do not restore old job manifests or access policy. Only reset completed history.
            warning=None
            try:
                inc.write({"status":"idle","restored_from":payload["backup"],"restore_safety_backup":safety})
            except OSError:
                warning="Data dipulihkan, tetapi catatan pekerjaan belum diperbarui; hubungi teknisi."
            try:
                recovery.prune(DATA/"backup",(safety,))
            except OSError:
                pass
            return {"restored":payload["backup"],"safety_backup":safety,"warning":warning,**counts}
    finally:
        ACTION.release()

class Handler(BaseHTTPRequestHandler):
    server_version="MultitekAdmin"
    timeout=30
    def log_message(self,fmt,*args):
        # Only request path/status; never Authorization or body.
        super().log_message(fmt,*args)
    def send(self,status,body,kind="application/json; charset=utf-8",challenge=False,attachment=False):
        self.send_response(status)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if attachment:
            self.send_header("Content-Disposition","attachment")
        if challenge:
            self.send_header("WWW-Authenticate",'Basic realm="Multitek Admin", charset="UTF-8"')
        self.end_headers()
        if self.command!="HEAD":
            self.wfile.write(body)
    def send_json(self,status,obj,challenge=False):
        self.send(status,json.dumps(obj,ensure_ascii=False).encode(),challenge=challenge)
    def authorized(self):
        if self.headers.get("Host") not in (f"localhost:{PORT}",f"127.0.0.1:{PORT}"):
            self.send_json(403,{"error":"Local SSH access only"})
            return False
        auth=self.headers.get("Authorization","")
        valid=False
        if auth.startswith("Basic ") and len(auth)<=2048:
            try:
                user,sep,password=base64.b64decode(auth[6:],validate=True).decode("utf-8").partition(":")
                if sep and user=="admin":
                    valid=self.server.credentials.verify(password)
            except (ValueError,UnicodeError):
                pass
        if not valid:
            self.send_json(401,{"error":"Authentication required"},True)
            return False
        return True
    def do_GET(self):
        if not self.authorized():
            return
        try:
            if self.path=="/":
                self.send(200,HTML.read_bytes(),"text/html; charset=utf-8")
            elif self.path=="/api/status":
                self.send_json(200,status())
            else:
                self.send_json(404,{"error":"Not found"})
        except (OSError,ValueError,sqlite3.Error):
            self.send_json(503,{"error":"Monitoring unavailable"})
    def do_POST(self):
        if not self.authorized():
            return
        if self.headers.get("Origin")!="http://"+self.headers.get("Host","") or self.headers.get("X-MTK-Admin")!="1" or self.headers.get("Content-Type")!="application/json":
            self.send_json(403,{"error":"Invalid request origin"})
            return
        if self.path in tuple("/api/jobs/"+x for x in ("list","manage","unblock","donation","poster")):
            try:
                import jobs_admin
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=2048:raise ValueError("Invalid request size")
                data=json.loads(self.rfile.read(n))
                storage_guard()
                self.send_json(200,jobs_admin.handle(self.path.rsplit("/",1)[1],data))
            except (ValueError,KeyError,TypeError) as e:
                self.send_json(409,{"error":str(e)[:180]})
            except (sqlite3.Error,OSError):
                self.send_json(503,{"error":"Penyimpanan lowongan belum siap"})
            return
        if self.path in tuple("/api/access/"+x for x in ("list","classify","document","account")):
            try:
                import restricted_access
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=16384:raise ValueError("Invalid request size")
                data=json.loads(self.rfile.read(n))
                storage_guard()
                if self.path=="/api/access/list" and data=={"settings_only":True}:
                    import admin_workflow
                    self.send_json(200,admin_workflow.settings(LIVE))
                elif self.path=="/api/access/list" and isinstance(data,dict) and set(data)=={"backup_keywords"}:
                    import backup_recovery
                    self.send_json(200,backup_recovery.saved_keywords(DATA/"backup",data["backup_keywords"]))
                else:
                    action=self.path.rsplit("/",1)[1]
                    if action=="list":
                        result=restricted_access.handle(LIVE,STAGE,WORK,action,data)
                    else:
                        import incremental
                        with incremental.policy_lock():
                            result=restricted_access.handle(LIVE,STAGE,WORK,action,data)
                    self.send_json(200,result)
            except (ValueError,KeyError,TypeError,sqlite3.Error,OSError) as e:
                self.send_json(409,{"error":str(e)[:250]})
            return
        if self.path=="/api/document-pipeline":
            try:
                import document_pipeline_admin as pipeline
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=2048:raise ValueError("Invalid request size")
                data=json.loads(self.rfile.read(n))
                storage_guard()
                if isinstance(data,dict) and data.get("action")=="download":
                    self.send(200,pipeline.download(data),"application/octet-stream",attachment=True)
                else:self.send_json(200,pipeline.handle(data))
            except (OSError,ValueError,TypeError,KeyError) as e:
                self.send_json(409,{"error":str(e)[:500]})
            return
        if self.path=="/api/auto-index/review":
            try:
                import auto_index_review
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=2048:
                    raise ValueError("Invalid request size")
                data=json.loads(self.rfile.read(n))
                storage_guard()
                if isinstance(data,dict) and data.get("action")=="original":
                    self.send(200,auto_index_review.original(data),"application/octet-stream",attachment=True)
                else:
                    self.send_json(200,auto_index_review.handle(data))
            except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError) as e:
                self.send_json(409,{"error":str(e)[:2000]})
            return
        if self.path in ("/api/incremental/approve","/api/incremental/publish","/api/incremental/discard"):
            try:
                import incremental
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=65536:
                    raise ValueError("Invalid request size")
                data=json.loads(self.rfile.read(n))
                storage_guard()
                action=self.path.rsplit("/",1)[1]
                if os.environ.get("MTK_AUTO_INDEX")=="1":
                    raise ValueError("Automatic indexing active; manual batch actions disabled")
                if action=="publish" and isinstance(data,dict) and data.get("use_saved_policy") is True:
                    import admin_workflow
                    result=admin_workflow.publish_saved(data)
                else:
                    result=incremental.approve(data) if action=="approve" else incremental.request(action,data)
                self.send_json(200,result)
            except (ValueError,KeyError,TypeError,sqlite3.Error,OSError) as e:
                self.send_json(409,{"error":str(e)[:250]})
            return
        if self.path in ("/api/review/search","/api/review/save","/api/review/revoke"):
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=16384:
                    raise ValueError("Invalid request size")
                data=json.loads(self.rfile.read(n))
                storage_guard()
                root=m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
                if self.path=="/api/review/search":
                    if not isinstance(data,dict) or set(data)!={"mode","q","brand","model"} or not all(isinstance(v,str) for v in data.values()):
                        raise ValueError("Invalid search")
                    with closing(m.connect_read(LIVE)) as c:
                        result=tables.search(c,data["q"],data["brand"],data["model"],data["mode"])
                        for row in result["results"]:
                            doc=c.execute("SELECT sha FROM docs WHERE id=?",(row["id"],)).fetchone()
                            row["sha"]=doc["sha"] if doc else ""
                        result["reviewed_results"]=reviews.find(c,LIVE,root,data["mode"],data["brand"],data["model"],[data["q"],*result.get("expanded",[])])
                    self.send_json(200,result)
                elif self.path=="/api/review/save":
                    self.send_json(200,reviews.save(LIVE,root,data))
                else:
                    self.send_json(200,reviews.revoke(LIVE,data))
            except (ValueError,KeyError,TypeError,sqlite3.Error,OSError) as e:
                self.send_json(409,{"error":str(e)[:250]})
            return
        if self.path=="/api/password":
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=2048:
                    raise ValueError("Invalid request size")
                body=json.loads(self.rfile.read(n))
                if not isinstance(body,dict) or set(body)!={"current","new"}:
                    raise ValueError("Invalid password request")
                self.server.credentials.change(body["current"],body["new"])
                self.send_json(200,{"changed":True})
            except (ValueError,TypeError,UnicodeError):
                self.send_json(400,{"error":"Password lama salah atau password baru tidak memenuhi syarat"})
            except OSError:
                self.send_json(503,{"error":"Penyimpanan password gagal; periksa status login"})
            return
        action={"/api/backup":"backup","/api/publish":"publish"}.get(self.path)
        if not action:
            self.send_json(404,{"error":"Not found"})
            return
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=256:
                raise ValueError("Invalid request size")
            data=json.loads(self.rfile.read(n))
            if action=="backup" and isinstance(data,dict) and data.get("confirm")=="RESTORE":
                self.send_json(200,perform_restore(data))
            else:
                if data!={"confirm":action.upper()}:
                    raise ValueError("Confirmation required")
                self.send_json(200,perform(action))
        except (ValueError,KeyError,TypeError,sqlite3.Error,OSError) as e:
            self.send_json(409,{"error":str(e)[:250]})

if __name__=="__main__":
    os.umask(0o077)
    credentials=Credentials(Path("/var/lib/multitek-mechanic-admin/password.json"),os.environ.pop("MTK_ADMIN_PASSWORD",""))
    server=ThreadingHTTPServer(("127.0.0.1",PORT),Handler)
    server.credentials=credentials
    print("Multitek Admin: http://127.0.0.1:8081 (loopback only)",flush=True)
    if os.environ.get("MTK_AUTO_INDEX")=="1":
        import auto_index
        threading.Thread(target=auto_index.loop, name="auto-index", daemon=True).start()
        print("Automatic append-only indexing enabled",flush=True)
    server.serve_forever()
