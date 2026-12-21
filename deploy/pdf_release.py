#!/usr/bin/python3
"""Manage the PDF reader from one pinned, root-owned Git build."""
import argparse
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pdf_paths import APP,MOUNT,HUB,ADMIN,BACKUPS,DROP,GATE,CACHE,ORIGINS,inspect_host

BASE="e3cf2873e63331262ca8688becf2070ce816aa5e"
OPERATOR=Path("/usr/local/sbin/multitek-pdf")
FLAG=f"""[Service]
Environment=MTK_PDF_TRANSLATE=1
Environment=MTK_PDF_CACHE={CACHE}
Environment=MTK_PDF_MODEL_DIGEST=""".encode()
ENV={"PATH":"/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin","LANG":"C.UTF-8",
     "GIT_TERMINAL_PROMPT":"0","SYSTEMD_PAGER":"cat","HOME":"/root"}
SHA=re.compile("[0-9a-f]{40}")
ALLOWED={"server.js","index.html","js/main.js","js/content_guard.js","js/pdf_reader.js",
         "js/page_translation.js","data/i18n.js","css/style.css","scripts/page_layout.py",
         "scripts/check_pdf_model.js","deploy/pdf_release.py","deploy/deploy-pdf.sh",
         "deploy/rollback-pdf.sh","docs/PDF-READER-V2.md","tests/test_page_layout.py",
         "tests/page_translation.test.js","tests/smoke_pdf_reader.py","tests/test_pdf_release.py",
         "tests/pdf_reader_ui.test.js","js/pdf_budget.js","deploy/pdf_pilot.py","deploy/pdf_pull.py",
         "tests/test_pdf_pilot.py","deploy/ollama-pilot.sh","deploy/pdf_paths.py",
         "deploy/build_pdf_operator.py","tests/test_pdf_paths.py","docs/START-HERE.md",
         "docs/INSTALL-CURRENT.md"}


def require(ok,msg):
    if not ok:
        raise RuntimeError(msg)


def trusted(path,folder=False):
    st=path.lstat()
    require((stat.S_ISDIR(st.st_mode) if folder else stat.S_ISREG(st.st_mode))
            and st.st_uid==0 and st.st_mode & 0o022==0,"Unsafe file or directory: "+str(path))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def run(*args,timeout=120):
    return subprocess.run(list(map(str,args)),env=ENV,cwd="/",check=True,
                          timeout=timeout,capture_output=True).stdout


def user(*args,timeout=120):
    return run("runuser","-u","mekanik","--",*args,timeout=timeout)


def git(*args):
    return user("git","--no-replace-objects","-C",APP,*args)


def rev(name="HEAD"):
    value=git("rev-parse","--verify",name+"^{commit}").decode().strip()
    require(SHA.fullmatch(value),"Expected complete SHA")
    return value


def ctl(*args):
    return run("systemctl","--no-pager",*args)


def manifest():
    with zipfile.ZipFile(sys.argv[0]) as z:
        return json.loads(z.read("reader-release.json"))


def layout(enabled=False):
    def show(unit,field):
        return ctl("show",unit,"-p",field,"--value").decode().strip()
    origin=git("remote","get-url","origin").decode().strip().removesuffix(".git")
    require(origin in ORIGINS,"Origin mismatch")
    data=inspect_host(show,enabled=enabled)
    revision=manifest()
    installed=rev()
    current_tree=git("rev-parse",installed+"^{tree}").decode().strip()
    require(installed==BASE or current_tree==revision["tree"],
            "Installed SHA differs from baseline and tested tree: "+installed)
    require(not git("status","--porcelain","--untracked-files=no"),"Tracked changes exist")
    data.update(installed=installed,base=BASE,tested=revision["pilot"],tree=revision["tree"])
    print(json.dumps(data),flush=True)


def active_digest():
    trusted(GATE.parent,True)
    trusted(GATE)
    lease=json.loads(GATE.read_text())
    now=time.time()*1000
    require(now<lease["until"]<=now+12000 and re.fullmatch("[a-f0-9]{64}",lease["digest"]),
            "Pilot gate expired. Run pdf_pilot.py serve")
    return lease["digest"]


def flag(digest):
    require(re.fullmatch("[a-f0-9]{64}",digest),"Invalid model digest")
    return FLAG+digest.encode()+b"\n"


def clean(expected,detached=False):
    require(git("branch","--show-current").strip()==(b"" if detached else b"main"),"Unexpected Git branch")
    if detached:require(rev("refs/heads/main")==BASE,"Main moved during pilot")
    require(rev()==expected,"Installed SHA changed or differs from baseline")
    require(not git("status","--porcelain","--untracked-files=no"),"Tracked changes exist")


def host():
    run("mountpoint","-q",MOUNT)
    require(ctl("show",HUB,"-p","User","--value").strip()==b"mekanik","Unexpected hub user")
    require(ctl("show",HUB,"-p","WorkingDirectory","--value").decode().strip()==str(APP),
            "Hub working directory differs")
    trusted(DROP.parent.parent,True)
    if os.path.lexists(DROP.parent):
        trusted(DROP.parent,True)


def http_check(path,status,checksum=None,port=8080):
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=4)
    try:
        conn.request("GET",path)
        r=conn.getresponse()
        require(r.status==status,"HTTP "+str(r.status)+" on "+path)
        if checksum:
            require(sha256(r.read(2*1024**2))==checksum,"Unexpected bytes: "+path)
    finally:
        conn.close()


def health(commit,enabled):
    assets=["index.html","js/main.js","css/style.css","data/i18n.js"]
    if enabled:
        assets.append("js/pdf_reader.js")
    expected={f:sha256(git("show",commit+":"+f)) for f in assets}
    deadline=time.monotonic()+30
    while True:
        try:
            for unit in (HUB,ADMIN):
                ctl("is-active","--quiet",unit)
            for name,digest in expected.items():
                http_check("/" if name=="index.html" else "/"+name,200,digest)
            http_check("/",401,port=8081)
            http_check("/api/session",204)
            http_check("/js/page_translation.js",404)
            http_check("/api/document/"+"a"*64+"/page/1/translation?target=id",400 if enabled else 404)
            return
        except (OSError,RuntimeError,subprocess.SubprocessError,http.client.HTTPException):
            if time.monotonic()>=deadline:
                raise
            time.sleep(2)


def verify_scope(old,target,manifest):
    require(manifest["base"]==old==BASE and old!=target,"Wrong release baseline")
    git("merge-base","--is-ancestor",old,target)
    require(git("rev-parse",target+"^{tree}").decode().strip()==manifest["tree"],
            "Target tree differs from the tested Git revision")
    files=git("diff","--name-only","--no-renames","-z",old,target).decode().split("\0")
    files=set(filter(None,files))
    require(files==set(manifest["sha256"]) and files<=ALLOWED,"Diff outside verified reader patch")
    for path in sorted(files):
        entry=git("ls-tree",target,"--",path)
        require(entry.startswith((b"100644 blob ",b"100755 blob ")),"Missing/unsupported file "+path)
        require(sha256(git("show",target+":"+path))==manifest["sha256"][path],"Different bytes: "+path)
        if not git("ls-tree",old,"--",path):
            require(not os.path.lexists(APP/path),"Untracked file would be overwritten: "+path)


def qa(target):
    # All checkout operations and candidate execution are unprivileged. No host secrets in test env.
    require({"eng","chi_sim","osd"}<=set(user("tesseract","--list-langs").decode().splitlines()),
            "Install eng, chi_sim and osd Tesseract packs first")
    out=user("env","-i","PATH="+ENV["PATH"],"LANG=C.UTF-8","bash","-ceu",r'''
set -o pipefail
umask 077
tmp=$(mktemp -d /tmp/mtk-pdf-XXXXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
export HOME="$tmp" MTK_I18N_AUTO_TRANSLATE=0 MTK_PRERENDER_ENABLED=0
git -C "$1" archive "$2" | tar -x -C "$tmp"
cd "$tmp"
node -e "if(+process.versions.node.split('.')[0]<22)process.exit(1);require('node:sqlite')"
for cmd in nice ionice prlimit pdftoppm pdftotext pdfinfo tesseract; do command -v "$cmd" >/dev/null; done
python3 -c 'import PIL'
npm run i18n:check >/dev/null
node --test --test-concurrency=2 tests/*.test.js > node.log || { tail -50 node.log >&2; exit 1; }
npm run test:index > python.log || { tail -50 python.log >&2; exit 1; }
node scripts/check_pdf_model.js
''',"reader-qa",APP,target,timeout=600)
    print(out.decode()[-500:],flush=True)


def prepare(trial=False):
    host()
    clean(BASE)
    require(not os.path.lexists(DROP),"PDF drop-in already exists")
    layout()
    release=manifest()
    if trial:
        git("fetch","--no-tags","origin","refs/pull/33/head")
        target=rev("FETCH_HEAD")
        require(target==release["pilot"],"PR #33 has changed. Review again.")
    else:
        git("fetch","--no-tags","origin","refs/heads/main:refs/remotes/origin/main")
        target=rev("refs/remotes/origin/main")
    verify_scope(BASE,target,release)
    digest=active_digest()
    health(BASE,False)
    print("Checking isolated QA and local model for "+target,flush=True)
    qa(target)
    require(digest==active_digest(),"Pilot changed during QA")
    clean(BASE)
    print("PLAN PASS",BASE,"->",target,flush=True)
    return target,digest


def backup(target,digest,trial):
    BACKUPS.mkdir(mode=0o700,exist_ok=True)
    trusted(BACKUPS,True)
    require(not BACKUPS.stat().st_mode & 0o077,"Backup root must be private")
    folder=Path(tempfile.mkdtemp(prefix="pdf-",dir=BACKUPS))
    code=git("archive","--format=tar",BASE)
    require(len(code)>1024,"Empty code archive")
    archive=folder/"before.tar"
    archive.write_bytes(code)
    archive_sha=sha256(code)
    require(sha256(archive.read_bytes())==archive_sha,"Archive verification failed")
    (folder/"release.json").write_text(json.dumps({"old":BASE,"target":target,"archive":archive_sha,"model":digest,"trial":trial}))
    print("ROLLBACK DIRECTORY:",folder,flush=True)
    return folder


def restore(folder,apply):
    require(folder.parent==BACKUPS and re.fullmatch(r"pdf-[A-Za-z0-9_-]+",folder.name),
            "Choose the precise backup directory")
    trusted(BACKUPS,True)
    trusted(folder,True)
    trusted(folder/"release.json")
    state=json.loads((folder/"release.json").read_text())
    trusted(folder/"before.tar")
    require(sha256((folder/"before.tar").read_bytes())==state["archive"],"Backup archive changed")
    target=state["target"]
    require(state["old"]==BASE and SHA.fullmatch(target) and target!=BASE,"Manifest mismatch")
    host()
    current=rev()
    require(current in (BASE,target),"Unexpected checkout; manual review required")
    detached=current==target and state["trial"]
    clean(current,detached)
    require(rev(BASE)==BASE,"Old commit unavailable")
    if os.path.lexists(DROP):
        trusted(DROP)
        require(DROP.read_bytes()==flag(state["model"]),"Drop-in changed. Review manually")
    print("ROLLBACK",current,"->",BASE,flush=True)
    if not apply:
        return
    if detached:
        git("switch","main")
    elif current!=BASE:
        git("reset","--keep",BASE)
    clean(BASE)
    if os.path.lexists(DROP):
        DROP.unlink()
    ctl("daemon-reload")
    ctl("restart",HUB)
    health(BASE,False)
    (folder/"outcome").write_text("ROLLED_BACK\n")
    print("ROLLBACK PASS. Live PDF, DB, vault and jobs were not restored.",flush=True)


def deploy(apply,expected,trial=False):
    target,digest=prepare(trial)
    if not apply:
        return
    require(target==expected,"Use --target with the full reviewed PLAN PASS target")
    folder=backup(target,digest,trial)
    clean(BASE)
    require(not os.path.lexists(DROP),"Drop-in appeared during QA")
    try:
        if trial:git("switch","--detach",target)
        else:git("merge","--ff-only",target)
        clean(target,trial)
        DROP.parent.mkdir(mode=0o755,exist_ok=True)
        trusted(DROP.parent,True)
        with DROP.open("xb") as f:
            f.write(flag(digest))
            f.flush()
            os.fchmod(f.fileno(),0o644)
            os.fsync(f.fileno())
        ctl("daemon-reload")
        ctl("restart",HUB)
        health(target,True)
        layout(enabled=True)
        # The watchdog can briefly pause while the hub is restarting.
        for _ in range(6):
            if GATE.exists():break
            time.sleep(1)
        require(active_digest()==digest,"Pilot stopped or changed")
        clean(target,trial)
        (folder/"outcome").write_text("ACTIVE_PENDING_MANUAL_QA\n")
        print("HEALTH PASS. Verify the manual, mobile UI and ACL on the host.",flush=True)
    except BaseException:
        print("Activation failed; attempting automatic reader rollback.",flush=True)
        restore(folder,True)
        raise


def main():
    os.umask(0o077)
    if sys.argv[1:]==["--version"]:
        revision=manifest()
        print(revision["pilot"],revision["tree"])
        return
    if sys.argv[1:] and sys.argv[1] not in ("-h","--help"):
        require(os.geteuid()==0,"Use root for the verified operator")
        require(Path(sys.argv[0]).absolute()==OPERATOR,"Use the installed /usr/local/sbin/multitek-pdf")
        for parent in OPERATOR.parents:trusted(parent,True)
        trusted(OPERATOR)
        if sys.argv[1] in ("paths","check","pull","probe","serve"):
            layout()
            if sys.argv[1]=="paths":return
            import pdf_pilot
            return pdf_pilot.main()
    parser=argparse.ArgumentParser(description=__doc__,epilog="Also: paths, check, pull, probe, serve --minutes 30, --version")
    parser.add_argument("operation",choices=("deploy","rollback"))
    parser.add_argument("--trial",action="store_true",help="Use pinned PR #33 on detached HEAD in the live portal")
    parser.add_argument("--target")
    parser.add_argument("--backup",type=Path)
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    def interrupt(*_):
        raise KeyboardInterrupt("Termination requested")
    signal.signal(signal.SIGTERM,interrupt)
    fd=os.open("/run/lock/multitek-deployment.lock",os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(fd,"a") as lock:
        st=os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022,"Unsafe lock")
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.operation=="rollback":
            require(args.backup and not args.target and not args.trial,"Use --backup DIRECTORY")
            restore(args.backup,args.apply)
        else:
            require(not args.backup,"Use --target SHA")
            if args.apply:
                require(args.target and SHA.fullmatch(args.target),"Expected --target 40-character SHA")
            deploy(args.apply,args.target,args.trial)


if __name__=="__main__":
    try:
        main()
    except (Exception,KeyboardInterrupt) as e:
        if isinstance(e,subprocess.CalledProcessError):
            message=(e.stderr or b"")[-1500:]
            if isinstance(message,bytes):message=message.decode(errors="replace")
            print("Command failed:",e.cmd[0],message,file=sys.stderr)
        else:
            print("HOLD:",str(e),file=sys.stderr)
        sys.exit(1)
