#!/usr/bin/python3
"""Scoped, exact-commit deployment of reviewed bulk pipeline and Admin UI updates.
No database/state restore, service-unit change, dependency install or vendor access.
Run only a reviewed root-owned copy, extracted with git as mekanik.
"""
import argparse
import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

APP=Path("/home/mekanik/mekanik.multitekindo.com")
MOUNT=Path("/home/office.multititekindo.com")
LIB=Path("/usr/local/libexec/multitek-document-pipeline")
VAULT=MOUNT/"document-pipeline-private"
BACKUPS=Path("/var/lib/multitek-deployments")
PIPE="multitek-mechanic-document-pipeline.service"
TIMER="multitek-mechanic-document-pipeline.timer"
ADMIN="multitek-mechanic-admin.service"
HUB="multitek-mechanic-hub.service"
SERVICES=(ADMIN,HUB,TIMER,"multitek-mechanic-scan.timer","multitek-mechanic-incremental.timer","multitek-mechanic-backup.timer")
MODULES=("document_pipeline.py","document_health.py","bulk_download.py","download_adapters.py","download_adapter_runner.py","download_range.py","download_intelligence.py")
# First manager release only permits the three existing downloader layers.
UPDATABLE={"bulk_download.py","download_adapters.py","download_intelligence.py","download_range.py"}
SHA=re.compile(r"[a-f0-9]{40}\Z")
ENV={"PATH":"/usr/sbin:/usr/bin:/sbin:/bin","LANG":"C.UTF-8","SYSTEMD_PAGER":"cat","GIT_TERMINAL_PROMPT":"0"}

def require(ok,message):
    if not ok:raise RuntimeError(message)

def say(message):
    print(message,flush=True)

def run(*args,check=True,timeout=120):
    return subprocess.run([str(a) for a in args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=check,timeout=timeout,env=ENV)

def git(*args,check=True):
    return run("runuser","-u","mekanik","--","git","-C",APP,*args,check=check)

def gtext(*args):
    return git(*args).stdout.decode("utf-8").strip()

def blob(rev,path):
    return git("show",rev+":"+path).stdout

def ctl(*args):
    return run("systemctl","--no-pager",*args)

def active(unit):
    ctl("is-active","--quiet",unit)

def trusted(path,directory=False):
    st=path.lstat()
    require((stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)) and st.st_uid==0 and not st.st_mode&0o022,"Unsafe root path: "+str(path))

def changed_modules(paths,allow_recovery_worker=False):
    modules=[]
    for path in paths:
        if path=="scripts/document_pipeline.py" and allow_recovery_worker:
            modules.append("document_pipeline.py")
        elif path.startswith("scripts/") and path.removeprefix("scripts/") in UPDATABLE:
            modules.append(path.removeprefix("scripts/"))
        elif path in {"README.md","CHANGELOG.md","TESTING.md","admin/index.html","index.html","data/i18n.js","package.json","deploy/deploy-manager.py","deploy/qa-bulk-download.sh"} or path.startswith("docs/") and path.endswith(".md") or path.startswith("tests/") and path.endswith((".py",".js")):
            continue
        else:raise RuntimeError("Unsupported change; use reviewed manual migration: "+path)
    return sorted(set(modules))

def verify_commit(rev):
    require(SHA.fullmatch(rev),"Expected full commit SHA")
    require(gtext("rev-parse",rev+"^{commit}")==rev,"Commit mismatch")

def preflight(old,tested,target,allow_recovery_worker=False):
    require(os.geteuid()==0,"Run as root")
    run("mountpoint","-q",MOUNT)
    trusted(LIB,True)
    # Directory check uses lstat and rejects symlink/writable ownership.
    for s in SERVICES:active(s)
    require(gtext("branch","--show-current")=="main","Production checkout must be main")
    require(gtext("rev-parse","HEAD")==old,"Unexpected installed commit")
    require(not gtext("status","--porcelain","--untracked-files=no"),"Tracked checkout changes")
    git("fetch","origin","main")
    for rev in (old,tested,target):verify_commit(rev)
    require(old!=target,"Target already installed; no deployment needed")
    require(git("merge-base","--is-ancestor",old,target,check=False).returncode==0,"Not a fast-forward")
    require(git("merge-base","--is-ancestor",target,"origin/main",check=False).returncode==0,"Target not in origin/main")
    require(git("diff","--quiet",tested,target,check=False).returncode==0,"Target differs from tested tree")
    paths=git("diff","--name-only","-z","--no-renames",old,target).stdout.decode("utf-8").split("\0")
    modules=changed_modules([p for p in paths if p],allow_recovery_worker)
    require(bool(blob(target,"admin/index.html")),"Missing target Admin UI")
    for name in MODULES:
        path=LIB/name
        trusted(path)
        require(path.read_bytes()==blob(old,"scripts/"+name),"Installed module mismatch: "+name)
    return modules

def drain(timeout):
    deadline=time.monotonic()+timeout
    while True:
        out=ctl("show",PIPE,"-p","ActiveState","-p","MainPID","-p","ControlPID","-p","Result").stdout.decode()
        fields=dict(line.split("=",1) for line in out.splitlines() if "=" in line)
        if fields.get("ActiveState") in ("inactive","failed") and fields.get("MainPID")=="0" and fields.get("ControlPID")=="0":
            require(fields.get("ActiveState")=="inactive" and fields.get("Result")=="success","Previous worker failed; inspect journal before update")
            say("WORKER IDLE: PASS");return
        require(time.monotonic()<deadline,"Drain timeout; no forced worker stop")
        say("DRAIN: "+fields.get("ActiveState","unknown")+" PID="+fields.get("MainPID","?"))
        time.sleep(5)

def atomic_module(path,data):
    fd,tmp=tempfile.mkstemp(prefix=".mtk-deploy-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data);f.flush();os.fchown(f.fileno(),0,0);os.fchmod(f.fileno(),0o644);os.fsync(f.fileno())
        os.replace(tmp,path)
        require(path.read_bytes()==data,"Module installation verification failed")
    finally:Path(tmp).unlink(missing_ok=True)

def health():
    active(ADMIN);active(HUB)
    for port,expected in ((8080,"200"),(8081,"401")):
        code=run("curl","--disable","--noproxy","*","--silent","--show-error","--max-time","10","-o","/dev/null","-w","%{http_code}","http://127.0.0.1:"+str(port)+"/").stdout.decode()
        require(code==expected,"Unexpected local HTTP "+str(port)+": "+code)
    say("PORTAL HTTP 200 / ADMIN HTTP 401: PASS")

def check_health():
    # systemd active may precede socket readiness; bounded startup checks.
    deadline=time.monotonic()+30
    while True:
        try:health();return
        except (RuntimeError,subprocess.SubprocessError):
            if time.monotonic()>=deadline:raise
            time.sleep(2)

def backup(old,target,modules):
    BACKUPS.mkdir(mode=0o700,exist_ok=True)
    trusted(BACKUPS,True)
    require(BACKUPS.stat().st_mode&0o077==0,"Backup directory not private")
    folder=Path(tempfile.mkdtemp(prefix="release-",dir=BACKUPS))
    for name in modules:
        shutil.copyfile(LIB/name,folder/name)
    state=VAULT/"state.json";trusted(state)
    shutil.copyfile(state,folder/"state.json")
    (folder/"admin-index.html").write_bytes(blob(old,"admin/index.html"))
    (folder/"manifest.json").write_text(json.dumps({"old":old,"target":target,"modules":modules,"state":"pre_activation","created":datetime.datetime.now(datetime.timezone.utc).isoformat()},indent=2))
    say("BACKUP: "+str(folder))
    return folder

def restore_code(old,target,modules,folder):
    ctl("stop",ADMIN)
    for name in modules:
        data=(folder/name).read_bytes()
        require(data==blob(old,"scripts/"+name),"Backup verification failed: "+name)
        atomic_module(LIB/name,data)
    current=gtext("rev-parse","HEAD")
    require(current in (old,target),"Checkout changed unexpectedly during deploy")
    if current!=old:git("reset","--keep",old)
    require(gtext("rev-parse","HEAD")==old,"Rollback commit mismatch")
    require(not gtext("status","--porcelain","--untracked-files=no"),"Rollback checkout dirty")
    ctl("start",ADMIN);check_health()
    say("CODE ROLLBACK VERIFIED; live state not restored")

def deploy(old,tested,target,apply=False,timeout=2700,allow_recovery_worker=False):
    modules=preflight(old,tested,target,allow_recovery_worker)
    data={n:blob(target,"scripts/"+n) for n in modules}
    for n,raw in data.items():compile(raw,n,"exec")
    say("PLAN: "+old+" -> "+target)
    say("MODULES: "+(", ".join(modules) or "none"))
    say("No database, service-unit, dependency or live state migration.")
    if not apply:
        say("PLAN PASS — no runtime changes");return
    paused=False;modified=False;activated=False;folder=None
    try:
        paused=True;ctl("stop",TIMER)
        drain(timeout)
        require(gtext("rev-parse","HEAD")==old and not gtext("status","--porcelain","--untracked-files=no"),"Checkout changed during drain")
        folder=backup(old,target,modules)
        modified=True
        ctl("stop",ADMIN)
        git("merge","--ff-only",target)
        require(gtext("rev-parse","HEAD")==target,"Checkout update failed")
        for n,raw in data.items():atomic_module(LIB/n,raw)
        for n in MODULES:require((LIB/n).read_bytes()==blob(target,"scripts/"+n),"Final module mismatch "+n)
        ctl("start",ADMIN);check_health()
        # After activation a worker may have made irreversible valid progress.
        activated=True
        ctl("start",TIMER)
        for s in SERVICES:active(s)
        ctl("start","--no-block",PIPE)
        (folder/"outcome.txt").write_text("ACTIVATION_REQUESTED\n")
        say("DEPLOY PASS — production cycle requested; acceptance pending")
    except BaseException:
        if paused:
            if activated:
                ctl("stop",TIMER)
                say("HOLD after activation: inspect worker; never restore stale state")
            else:
                try:
                    if modified:restore_code(old,target,modules,folder)
                    ctl("start",TIMER);active(TIMER)
                    say("SCHEDULER RESTORED")
                except BaseException:
                    say("HOLD: rollback could not be verified; scheduler remains stopped if possible")
                    ctl("stop",TIMER)
                    raise
        raise

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--old",required=True)
    p.add_argument("--tested",required=True)
    p.add_argument("--target",required=True)
    p.add_argument("--apply",action="store_true")
    p.add_argument("--allow-recovery-worker",action="store_true",help="Explicitly authorize reviewed document_pipeline.py update")
    p.add_argument("--drain-seconds",type=int,default=2700)
    a=p.parse_args()
    require(os.geteuid()==0,"Run as root")
    require(all(SHA.fullmatch(x) for x in (a.old,a.tested,a.target)),"Expected full SHA values")
    require(5<=a.drain_seconds<=2700,"Invalid drain timeout")
    def interrupted(signum,frame):raise KeyboardInterrupt("Signal "+str(signum))
    signal.signal(signal.SIGTERM,interrupted)
    fd=os.open("/run/lock/multitek-deployment.lock",os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(fd,"a") as lock:
        st=os.fstat(lock.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022,"Unsafe deployment lock")
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        deploy(a.old,a.tested,a.target,a.apply,a.drain_seconds,a.allow_recovery_worker)

if __name__=="__main__":
    try:main()
    except (RuntimeError,OSError,subprocess.SubprocessError,KeyboardInterrupt) as e:
        say("HOLD: "+str(e));sys.exit(1)
