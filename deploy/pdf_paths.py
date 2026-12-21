"""Canonical reader paths from START-HERE, the live unit templates and deploy-manager."""
import os
from pathlib import Path
import pwd
import stat

APP=Path("/home/mekanik/mekanik.multitekindo.com")
MOUNT=Path("/home/office.multititekindo.com")
DATA=MOUNT/"mechanic-hub-data"
MANUAL=MOUNT/"port3/MANUAL BOOK"
INDEX=DATA/"database/manuals.sqlite"
CACHE=DATA/"cache"
LOGS=DATA/"logs"
HOME=DATA/"ollama"
LEGACY=MOUNT/"multitek-pdf-ollama"
# Visible only in the transient service mount namespace.
PRIVATE=Path("/home/ollama")
GATE=Path("/run/multitek-pdf-pilot/ready.json")
BACKUPS=Path("/var/lib/multitek-deployments")
HUB="multitek-mechanic-hub.service"
ADMIN="multitek-mechanic-admin.service"
DROP=Path("/etc/systemd/system")/(HUB+".d")/"85-pdf-translation.conf"
ORIGINS=("https://github.com/multitek-indo/mekanik.multitekindo.com",
         "git@github.com:multitek-indo/mekanik.multitekindo.com")


def require(ok,message):
    if not ok:raise RuntimeError(message)


def runtime(unit,show,proc=Path("/proc"),enabled=False):
    # Compare only known path variables, never source env files or print secrets.
    require(show(unit,"User")=="mekanik",unit+" user differs")
    require(show(unit,"WorkingDirectory")==str(APP),unit+" WorkingDirectory differs")
    pid=int(show(unit,"MainPID"))
    require(pid>1,unit+" is not running")
    task=proc/str(pid)
    require((task/"cwd").resolve(strict=True)==APP,unit+" process working directory differs")
    wanted={"MTK_DATA_ROOT":DATA,"MTK_INDEX_DB":INDEX,"MTK_MANUAL_ROOT":MANUAL}
    if unit==HUB:wanted["MTK_PDF_CACHE"]=CACHE
    values={}
    for entry in (task/"environ").read_bytes().split(b"\0"):
        key,sep,value=entry.partition(b"=")
        name=os.fsdecode(key)
        if sep and name in wanted:values[name]=os.fsdecode(value)
    for name,expected in wanted.items():
        if name=="MTK_PDF_CACHE" and not enabled and name not in values:continue
        require(values.get(name)==str(expected),f"{unit} {name} missing or differs from {expected}")
    require(str(pid)==show(unit,"MainPID"),unit+" restarted during checks")


def inspect_host(show,enabled=False):
    require(os.path.ismount(MOUNT),"Data mount missing: "+str(MOUNT))
    dev=MOUNT.stat().st_dev
    uid=pwd.getpwnam("mekanik").pw_uid
    for directory in (APP,MOUNT,DATA,MANUAL,INDEX.parent,CACHE,LOGS):
        require(directory.resolve(strict=True)==directory and directory.is_dir(),
                "Unexpected directory or symlink: "+str(directory))
        if directory!=APP:
            require(directory.stat().st_dev==dev,"Different filesystem: "+str(directory))
    for directory in (DATA,CACHE,LOGS):
        st=directory.stat()
        require(st.st_uid==uid and not st.st_mode&0o022,"Check owner or permissions: "+str(directory))
    require(not CACHE.stat().st_mode&0o077,"Expected private DATA/cache for mekanik")
    require(stat.S_ISREG(INDEX.lstat().st_mode) and INDEX.stat().st_dev==dev,"Unexpected live index")
    for unit in (HUB,ADMIN):runtime(unit,show,enabled=enabled)
    return dict(checkout=str(APP),mount=str(MOUNT),data=str(DATA),manual=str(MANUAL),
                index=str(INDEX),translation_cache=str(CACHE),logs=str(LOGS),model_home=str(HOME),
                model_present=HOME.is_dir(),legacy_present=os.path.lexists(LEGACY),backup=str(BACKUPS))


def model_home(user,create=False):
    # Never recurse through the private hub data, relax its ACLs or follow an existing link.
    require(user.pw_uid>0,"Need an unprivileged Ollama user")
    flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY
    parent=os.open(DATA,flags)
    try:
        device=os.fstat(parent).st_dev
        require(device==MOUNT.stat().st_dev,"Model data is on a different filesystem")
        created=False
        if not os.path.lexists(HOME):
            require(not os.path.lexists(LEGACY),"Existing old model store. Review before creating "+str(HOME))
            if not create:return False
            os.mkdir(HOME.name,0o700,dir_fd=parent)
            created=True
        fd=os.open(HOME.name,flags,dir_fd=parent)
        try:
            st=os.fstat(fd)
            require(st.st_dev==device and not st.st_mode&0o077,"Check private model store mode and disk")
            if created:
                require(st.st_uid==os.geteuid() and not os.listdir(fd),"Model store changed during setup")
                os.fchown(fd,user.pw_uid,user.pw_gid)
            require(os.fstat(fd).st_uid==user.pw_uid and os.path.samestat(st,HOME.lstat()),
                    "Unexpected model owner or directory")
            for part in ("models",".ollama"):
                if os.path.lexists(HOME/part):
                    child=(HOME/part).lstat()
                    require(stat.S_ISDIR(child.st_mode) and child.st_dev==device and child.st_uid==user.pw_uid,
                            "Invalid model subdirectory: "+part)
            return True
        finally:os.close(fd)
    finally:os.close(parent)
