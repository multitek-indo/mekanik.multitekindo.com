#!/usr/bin/python3
"""Foreground, time-limited Ollama pilot. Run an operator-owned copy with python3 -I."""
import argparse
import fcntl
import http.client
import json
import math
import os
from pathlib import Path
import pwd
import queue
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time

UNIT="multitek-pdf-ollama.service"
MODEL="qwen3:4b"
PORT=11435
MOUNT=Path("/home/office.multititekindo.com")
HOME=MOUNT/"multitek-pdf-ollama"
GATE=Path("/run/multitek-pdf-pilot/ready.json")
CG=Path("/sys/fs/cgroup")
MIB=1024**2
HIGH=3328*MIB
MAX=3840*MIB
LIMITS={"rbps":48*MIB,"wbps":8*MIB,"riops":800,"wiops":200}
ENV={"PATH":"/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin","LANG":"C.UTF-8","SYSTEMD_PAGER":"cat"}


def require(ok,msg):
    if not ok:
        raise RuntimeError(msg)


def log(event,**data):
    print(json.dumps(dict(time=time.strftime("%FT%T%z"),event=event,**data)),flush=True)


def run(*args):
    return subprocess.run(list(map(str,args)),env=ENV,cwd="/",text=True,capture_output=True,
                          timeout=25,check=True).stdout.strip()


def api(path,payload=None,timeout=3):
    c=http.client.HTTPConnection("127.0.0.1",PORT,timeout=timeout)
    try:
        c.request("GET" if payload is None else "POST","/api/"+path,
                  None if payload is None else json.dumps(payload),{"Content-Type":"application/json"})
        r=c.getresponse()
        require(r.status==200,"Local Ollama "+path+" HTTP "+str(r.status))
        return json.loads(r.read(1024*1024))
    finally:
        c.close()


def portal():
    start=time.monotonic()
    c=http.client.HTTPConnection("127.0.0.1",8080,timeout=1)
    try:
        c.request("GET","/")
        r=c.getresponse()
        if r.status!=200 or not r.read(1024*1024):
            return -1
        return round(1000*(time.monotonic()-start),2)
    except (OSError,http.client.HTTPException):
        return -1
    finally:
        c.close()


def disks():
    # Traverse the block stack explicitly, including LVM root and a separate data partition.
    devices={}
    for mount in (Path("/"),MOUNT):
        source=run("findmnt","-nro","SOURCE","--mountpoint",mount)
        require(source.startswith("/dev/"),"Expected local block device at "+str(mount))
        lines=run("lsblk","-srno","NAME,TYPE,MAJ:MIN",source).splitlines()
        found=False
        for line in lines:
            name,kind,ident=line.split()
            if kind=="disk":
                require(re.fullmatch("[a-zA-Z0-9_-]+",name) and re.fullmatch(r"\d+:\d+",ident),
                        "Unsupported device name")
                devices[ident]="/dev/"+name
                found=True
        require(found,"Cannot find backing disk for "+source)
    return devices


def psi(resource,scope):
    data=Path("/proc/pressure",resource).read_text().splitlines()
    row=next((x for x in data if x.startswith(scope+" ")),None)
    require(row,"PSI unavailable for "+resource)
    return float(dict(item.split("=") for item in row.split()[1:])["avg10"])


def host():
    available=int(re.search(r"MemAvailable:\s+(\d+)",Path("/proc/meminfo").read_text())[1])//1024
    cpu=list(map(int,Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    vm=dict(line.split() for line in Path("/proc/vmstat").read_text().splitlines())
    return dict(avail_MiB=available,load1=round(os.getloadavg()[0],2),cpus=len(os.sched_getaffinity(0)),
                psi_cpu=psi("cpu","some"),psi_mem=psi("memory","full"),psi_io=psi("io","full"),
                ticks=sum(cpu),idle=cpu[3],wait=cpu[4],swap_out=int(vm["pswpout"]))


def pressure(s,prev=None):
    if s["avail_MiB"]<2048:return "RAM"
    if s["load1"]>=.7*s["cpus"] or s["psi_cpu"]>=30:return "CPU"
    if s["psi_mem"]>=1:return "memory stalls"
    if s["psi_io"]>=5:return "IO stalls"
    if prev:
        ticks=max(1,s["ticks"]-prev["ticks"])
        s["iowait_pct"]=round(100*(s["wait"]-prev["wait"])/ticks,2)
        s["busy_pct"]=round(100*(1-(s["idle"]-prev["idle"])/ticks)-s["iowait_pct"],2)
        if s["iowait_pct"]>=10:return "iowait"
        if s["busy_pct"]>=85:return "busy"
        if s["swap_out"]>prev["swap_out"]:return "swap out"
    return ""


def unit_state():
    try:return run("systemctl","show",UNIT,"-p","LoadState","--value")
    except subprocess.CalledProcessError as e:
        if e.returncode==4 and e.stdout.strip()=="not-found":return "not-found"
        raise


def listener(cg):
    lines=run("ss","-H","-ltnp","sport","=",":"+str(PORT)).splitlines()
    require(len(lines)==1 and lines[0].split()[3]==f"127.0.0.1:{PORT}","Pilot must listen on loopback only")
    pids=set(re.findall(r"pid=(\d+)",lines[0]))
    require(pids and pids<=set((cg/"cgroup.procs").read_text().split()),"Listener outside pilot cgroup")


def preflight(pull):
    require({"cpu","io","memory"}<=set((CG/"cgroup.controllers").read_text().split()),"Need cgroup v2 cpu, memory, io")
    require(shutil.which("ss",path=ENV["PATH"]),"Install iproute2 first")
    require(os.path.ismount(MOUNT),"Check data mount "+str(MOUNT))
    require(shutil.disk_usage(MOUNT).free>=(8 if pull else 4)*1024**3,"Insufficient data space")
    require(shutil.disk_usage("/").free>=3*1024**3,"Insufficient root space")
    devices=disks()
    info=host()
    log("host",devices=devices,**info)
    require(info["cpus"]>=4 and info["avail_MiB"]>=5500,"Need >=4 CPUs and >=5500 MiB available before start")
    require(not pressure(info),"Host busy: "+pressure(info))
    require(unit_state()=="not-found","Unit already present")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",PORT))
    binary=shutil.which("ollama",path=ENV["PATH"])
    require(binary,"Install the official local Ollama binary first")
    exe=Path(binary).resolve(strict=True)
    for f in (exe,*exe.parents):
        require(f.stat().st_uid==0 and not f.stat().st_mode&0o022,"Check ownership of "+str(f))
    user=pwd.getpwnam("ollama")
    require(user.pw_uid>0,"Use an unprivileged ollama account")
    require(run("runuser","-u","ollama","--","test","-x",MOUNT)=="","ollama cannot reach data mount")
    return devices,info,user,str(exe)


def properties(devices,quota,lifetime,pull):
    flags=["User=ollama","UMask=0077","Nice=15","IOSchedulingClass=best-effort","IOSchedulingPriority=7",
           "CPUAccounting=yes","MemoryAccounting=yes","IOAccounting=yes","CPUWeight=10","IOWeight=10",
           "CPUQuota="+str(quota)+"%","MemoryHigh="+str(HIGH),"MemoryMax="+str(MAX),"MemorySwapMax=0",
           "OOMPolicy=kill","OOMScoreAdjust=600","TasksMax=128","RuntimeMaxSec="+str(lifetime),
           "Restart=no","KillMode=control-group","TimeoutStopSec=8","PrivateTmp=yes","PrivateDevices=yes",
           "NoNewPrivileges=yes","ProtectSystem=strict","ProtectHome=read-only","ReadWritePaths="+str(HOME),
           "WorkingDirectory="+str(HOME),"ProtectControlGroups=yes","ProtectKernelTunables=yes"]
    if not pull:
        flags.extend(["IPAddressDeny=any","IPAddressAllow=localhost"])
    for dev in devices.values():
        for name,key in (("ReadBandwidth","rbps"),("WriteBandwidth","wbps"),("ReadIOPS","riops"),("WriteIOPS","wiops")):
            flags.append(f"IO{name}Max={dev} {LIMITS[key]}")
    return flags


def launch(devices,quota,lifetime,binary,pull):
    env=dict(HOME=str(HOME),OLLAMA_MODELS=str(HOME/"models"),OLLAMA_HOST=f"127.0.0.1:{PORT}",
             OLLAMA_NO_CLOUD="1",OLLAMA_NUM_PARALLEL="1",OLLAMA_MAX_LOADED_MODELS="1",
             OLLAMA_MAX_QUEUE="1",OLLAMA_KEEP_ALIVE="60s",OLLAMA_CONTEXT_LENGTH="4096",
             OMP_NUM_THREADS="2",GOMAXPROCS="2",CUDA_VISIBLE_DEVICES="-1")
    run("systemd-run","--collect","--unit="+UNIT,"--service-type=exec",
        *["--property="+p for p in properties(devices,quota,lifetime,pull)],
        *["--setenv="+k+"="+v for k,v in env.items()],binary,"serve")


def verify(cg,devices,quota):
    limit,period=map(int,(cg/"cpu.max").read_text().split())
    require(0<limit*100<=quota*period,"CPU quota missing")
    for name,n in (("memory.max",MAX),("memory.high",HIGH),("memory.swap.max",0)):
        require(int((cg/name).read_text())==n,"Mismatch "+name)
    stats={}
    for line in (cg/"io.max").read_text().splitlines():
        device,*parts=line.split()
        stats[device]=dict(pair.split("=") for pair in parts)
    for dev in devices:
        for k,n in LIMITS.items():
            require(stats.get(dev,{}).get(k)==str(n),"Missing io.max "+dev+" "+k)


def usage(cg):
    def counter(file,key):
        return int(dict(x.split() for x in (cg/file).read_text().splitlines())[key])
    rows=[dict(pair.split("=") for pair in x.split()[1:]) for x in (cg/"io.stat").read_text().splitlines()]
    return dict(ts=time.monotonic(),cpu=counter("cpu.stat","usage_usec"),
                high=counter("memory.events","high"),oom=counter("memory.events","oom"),
                ram_MiB=int((cg/"memory.current").read_text())//MIB,
                **{k:sum(int(r.get(k,0)) for r in rows) for k in ("rbytes","wbytes")})


def gate(digest=None):
    if not digest:
        GATE.unlink(missing_ok=True)
        return
    tmp=GATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(digest=digest,until=int(time.time()*1000)+9000)))
    tmp.chmod(0o644)
    tmp.replace(GATE)


def model():
    for row in api("tags")["models"]:
        if (row["name"]==MODEL and not row.get("remote_host") and not row.get("remote_model")
                and row["size"]>10**9 and re.fullmatch("[a-f0-9]{64}",row["digest"])):
            return row["digest"]
    raise RuntimeError("Missing local qwen3:4b in pilot storage. Run pull once.")


def inference():
    payload=dict(model=MODEL,stream=False,think=False,keep_alive="60s",
                 options=dict(temperature=0,num_ctx=4096,num_thread=2,num_predict=160),
                 system="Translate the Chinese sentence into Indonesian. Return the translation only. Keep codes unchanged.",
                 prompt="请检查编码器连接和参数 P-23。")
    start=time.monotonic()
    reply=api("generate",payload,150)
    text=reply.get("response","")
    require(reply.get("done") and "P-23" in text and re.search("periksa|cek|pastikan",text,re.I),
            "Check synthetic Mandarin translation")
    return dict(seconds=round(time.monotonic()-start,2),load_s=round(reply.get("load_duration",0)/1e9,2),
                tokens=reply.get("eval_count"),text=text[:180])


def supervise(cg,devices,quota,op,minutes,base):
    prev=usage(cg)
    old=host()
    latencies=[]
    strikes=0
    peak=0
    low=old["avail_MiB"]
    maxcpu=0
    def tick(mode,digest=None):
        nonlocal old,prev,strikes,peak,low,maxcpu
        verify(cg,devices,quota)
        s=host()
        now=usage(cg)
        dt=max(.001,now["ts"]-prev["ts"])
        cpu=round((now["cpu"]-prev["cpu"])/dt/10000,1)
        peak=max(peak,now["ram_MiB"])
        low=min(low,s["avail_MiB"])
        maxcpu=max(maxcpu,cpu)
        ms=portal()
        if ms>=0:latencies.append(ms)
        reason=pressure(s,old if dt>=.3 else None)
        if ms<0 or ms>max(250,5*base):reason=reason or "portal"
        if now["oom"] or s["avail_MiB"]<1536:raise RuntimeError("Emergency stop: OOM or RAM <1536 MiB")
        strikes=strikes+1 if reason else 0
        gate(None if reason else digest)
        log(mode,portal_ms=ms,hold=reason,ai_cpu_pct=cpu,ai_MiB=now["ram_MiB"],high_events=now["high"],
            read_MiBs=round((now["rbytes"]-prev["rbytes"])/dt/MIB,2),
            write_MiBs=round((now["wbytes"]-prev["wbytes"])/dt/MIB,2),**s)
        old,prev=s,now
        require(strikes<3,"Pressure sustained: "+reason)
    def monitored(fn,mode):
        result=queue.Queue()
        def worker():
            try:result.put((True,fn()))
            except Exception as e:result.put((False,e))
        threading.Thread(target=worker,daemon=True).start()
        while True:
            try:ok,value=result.get(timeout=2)
            except queue.Empty:
                tick(mode)
                continue
            tick(mode)
            if not ok:raise value
            return value
    if op=="pull":
        reply=monitored(lambda:api("pull",dict(model=MODEL,stream=False),1800),"pull")
        require(reply.get("status")=="success","Download did not finish")
        log("downloaded",digest=model())
        return
    digest=model()
    for stage in (["cold","warm"] if op=="probe" else ["canary"]):
        log(stage,digest=digest,**monitored(inference,stage+"_sample"))
        require(not strikes,"Host busy after canary")
    if op=="serve":
        until=time.monotonic()+minutes*60
        tick("serve",digest)
        require(not strikes,"Pilot gate not ready")
        log("READY",minutes=minutes,digest=digest)
        while time.monotonic()<until:
            time.sleep(2)
            tick("serve",digest)
    require(latencies,"No valid portal samples")
    log("summary",baseline_ms=base,p95_ms=sorted(latencies)[math.ceil(len(latencies)*.95)-1],
        samples=len(latencies),peak_sample_MiB=peak,min_available_MiB=low,max_cpu_pct=maxcpu)


def pilot(op,minutes):
    devices,info,user,binary=preflight(op=="pull")
    quota=200 if info["cpus"]>=8 else 150
    baseline=[]
    for _ in range(8):
        ms=portal()
        require(0<=ms<250,"Check localhost hub before starting")
        baseline.append(ms)
        time.sleep(.3)
    log("baseline",portal_ms=baseline,quota_pct=quota)
    if op=="check":return
    if not os.path.lexists(HOME):
        HOME.mkdir(mode=0o700)
        os.chown(HOME,user.pw_uid,user.pw_gid,follow_symlinks=False)
    st=HOME.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid==user.pw_uid and not st.st_mode&0o077
            and st.st_dev==MOUNT.stat().st_dev,"Check private model home "+str(HOME))
    lifetime={"serve":minutes*60+210,"probe":360,"pull":1860}[op]
    gate()
    launch(devices,quota,lifetime,binary,op=="pull")
    try:
        path=run("systemctl","show",UNIT,"-p","ControlGroup","--value")
        require(path=="/system.slice/"+UNIT,"Unexpected cgroup")
        cg=CG/path.lstrip("/")
        verify(cg,devices,quota)
        log("caps_verified",cpu_pct=quota,high_MiB=HIGH//MIB,max_MiB=MAX//MIB,per_device=LIMITS)
        for _ in range(50):
            try:
                api("version")
                break
            except OSError:time.sleep(.2)
        else:raise RuntimeError("Ollama failed to start")
        listener(cg)
        supervise(cg,devices,quota,op,minutes,max(baseline))
    finally:
        try:gate()
        finally:
            if unit_state()!="not-found":
                run("systemctl","stop",UNIT)
            log("stopped")


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation",choices=["check","pull","probe","serve"])
    parser.add_argument("--minutes",type=int,default=30)
    args=parser.parse_args()
    require(5<=args.minutes<=120,"Choose 5 to 120 minutes")
    require(os.geteuid()==0,"Use root on the VPS")
    folder=GATE.parent
    folder.mkdir(exist_ok=True)
    st=folder.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022,"Unsafe runtime directory")
    folder.chmod(0o755)
    def interrupt(*_):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM,interrupt)
    signal.signal(signal.SIGHUP,interrupt)
    with (folder/"pilot.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        pilot(args.operation,args.minutes)


if __name__=="__main__":
    try:main()
    except KeyboardInterrupt:
        sys.exit(130)
    except subprocess.CalledProcessError as e:
        print("HOLD",e.cmd[0],(e.stderr or "")[-700:],file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print("HOLD",str(e),file=sys.stderr)
        sys.exit(1)
