"""Offline tests. No calls to the host system manager or an actual model."""
import asyncio
import json
import os
import socket
import subprocess
from types import SimpleNamespace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deploy"))
import pdf_pilot as p
import pdf_pull as pull


class PilotTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cg=Path(tmp.name)
        self.devices={"8:0":"/dev/sda","8:16":"/dev/sdb"}
        self.s=dict(avail_MiB=6000,psi_cpu=0,psi_mem=0,psi_io=0,cpus=8,load1=.3,
                    ticks=1000,idle=950,wait=0,swap_out=0,sample_us=0,io_full_us=0)
        self.limits={"cpu.max":"200000 100000","memory.high":str(p.HIGH),"memory.max":str(p.MAX),
                     "memory.swap.max":"0","io.max":"\n".join(d+" "+" ".join(f"{k}={n}" for k,n in
                         p.LIMITS.items()) for d in self.devices)}
        for k,v in self.limits.items():(self.cg/k).write_text(v)

    def test_cgroup_must_enforce_all_limits(self):
        p.verify(self.cg,self.devices,200)
        for name,value in self.limits.items():
            with self.subTest(name=name):
                (self.cg/name).write_text("8:0 rbps=max" if name=="io.max" else "max 100000")
                with self.assertRaises((RuntimeError,ValueError)):
                    p.verify(self.cg,self.devices,200)
                (self.cg/name).write_text(value)
        with self.assertRaises(RuntimeError):
            p.verify(self.cg,self.devices,150)

    def test_limits_set_for_both_backing_disks(self):
        flags=p.properties(self.devices,150,500,False)
        for k in ("CPUQuota=150%","MemorySwapMax=0","RuntimeMaxSec=500","IPAddressDeny=any",
                  "IOReadBandwidthMax=/dev/sdb 50331648","IOWriteIOPSMax=/dev/sda 200"):
            self.assertIn(k,flags)
        self.assertNotIn("IPAddressDeny=any",p.properties(self.devices,200,500,True))

    def test_maps_lvm_and_partition_to_disks(self):
        with patch.object(p,"run",side_effect=["/dev/mapper/vg-root","vg-root lvm 253:0\nsda3 part 8:3\nsda disk 8:0",
                                             "/dev/sdb1","sdb1 part 8:17\nsdb disk 8:16"]):
            self.assertEqual(p.disks(),self.devices)

    def test_every_pressure_reason_stops_admission(self):
        self.assertEqual(p.pressure(self.s),"")
        for k,n in (("avail_MiB",1800),("psi_io",6),("psi_mem",2),("load1",6),("psi_cpu",40),
                    ("wait",11),("swap_out",1),("idle",960)):
            s=dict(self.s,ticks=1100,idle=1040,sample_us=2_000_000)
            s[k]=n
            self.assertTrue(p.pressure(s,self.s),k)

    def test_lease_revocation(self):
        with patch.object(p,"GATE",self.cg/"test.json"):
            p.gate("a"*64)
            self.assertEqual(json.loads(p.GATE.read_text())["digest"],"a"*64)
            p.gate()
            self.assertFalse(p.GATE.exists())

    def test_no_inference_after_failed_checks_and_cleanup_on_error(self):
        import types
        owner=types.SimpleNamespace(pw_uid=0,pw_gid=0)
        with patch.object(p,"preflight",return_value=(self.devices,self.s,owner,"/bin/false")), \
             patch.object(p,"model_home",return_value=True),patch.object(p,"MOUNT",self.cg), \
             patch.object(p,"portal",return_value=4),patch.object(p.time,"sleep"), \
             patch.object(p,"gate") as gate,patch.object(p,"launch"),patch.object(p,"log"), \
             patch.object(p,"run",side_effect=["/system.slice/"+p.UNIT,"loaded",""]) as run, \
             patch.object(p,"verify",side_effect=RuntimeError("io.max")),patch.object(p,"inference") as infer:
            owner.pw_uid=self.cg.stat().st_uid
            with self.assertRaisesRegex(RuntimeError,"io.max"):p.pilot("probe",5)
            infer.assert_not_called()
            gate.assert_called_with()
            run.assert_called_with("systemctl","stop",p.UNIT)

    def test_only_verified_listener_can_be_used(self):
        (self.cg/"cgroup.procs").write_text("1234\n")
        for address,pid,ok in (("127.0.0.1",1234,True),("0.0.0.0",1234,False),("127.0.0.1",8765,False)):
            line=f'LISTEN 0 128 {address}:11435 0.0.0.0:* users:(("ollama",pid={pid},fd=7))'
            with patch.object(p,"run",return_value=line):
                if ok:p.listener(self.cg)
                else:
                    with self.assertRaises(RuntimeError):p.listener(self.cg)

    def test_psi_uses_full_row_and_rejects_invalid_measurements(self):
        prefix="some avg10=37.00 total=20000\nfull "
        with patch.object(Path,"read_text",return_value=prefix+"avg10=19.26 total=8000"):
            self.assertEqual(p.psi("io","full"),(19.26,8000))
        for suffix in ("avg10=nan total=0","avg10=0 total=-1","avg10=0"):
            with patch.object(Path,"read_text",return_value=prefix+suffix):
                with self.assertRaises((RuntimeError,KeyError)):p.psi("io","full")
        for ts,total in ((0,10),(10,0)):
            with self.assertRaisesRegex(RuntimeError,"Invalid IO"):
                p.pressure(dict(self.s,sample_us=ts,io_full_us=total),dict(self.s,io_full_us=1))

    def sample(self,i,avg=0,total=0,**kw):
        row=dict(self.s,ticks=1000+i*2000,idle=950+i*1950,sample_us=i*2_000_000,
                 psi_io=avg,io_full_us=total)
        row.update(kw)
        return row

    def simulate(self,rows,op="pull",ms=3,results=None,dirty=0,writeback=0,traffic=200*p.MIB):
        stats=dict(cpu=0,ts=1,ram_MiB=100,high=0,oom=0,rbytes=0,wbytes=0,
                   dirty=dirty,writeback=writeback,devices={})
        monitor=SimpleNamespace(total=traffic,read=lambda:{"relay_MiB":traffic/p.MIB}) if op=="pull" else None
        self.events=[]
        self.leases=[]
        self.actions=[]
        def record(name,**fields):
            self.actions.append(("log",name))
            self.events.append(dict(event=name,**fields))
        with patch.object(p,"usage",return_value=stats),patch.object(p,"host",side_effect=rows), \
             patch.object(p,"portal",return_value=ms,side_effect=ms if isinstance(ms,list) else None), \
             patch.object(p,"run",side_effect=lambda *args:self.actions.append(args)), \
             patch.object(p,"gate",side_effect=self.leases.append), \
             patch.object(p,"model",return_value="a"*64),patch.object(p,"log",side_effect=record), \
             patch.object(p.threading,"Thread"),patch.object(p.time,"sleep"), \
             patch.object(p.queue.Queue,"get",side_effect=results or p.queue.Empty()):
            p.supervise(self.cg,self.devices,200,op,5,2,monitor)

    def test_first_failed_pull_probe_stops_before_logging(self):
        # First failed HTTP sample during pull. A second sample is not needed.
        for op in ("pull","probe","serve"):
            with self.assertRaisesRegex(RuntimeError,"Emergency stop: portal"):
                self.simulate([self.s,self.sample(1,total=138780,wait=17)],op,ms=-1)
            self.assertEqual(self.actions[0],("systemctl","--no-block","stop",p.UNIT))
            self.assertEqual(self.leases,[None])
            self.assertEqual(self.events[0]["host_hold"],"IO stalls")
            self.assertEqual(self.events[0]["io_full_pct"],6.939)
            self.assertEqual(self.events[0]["strikes"],1)

    def test_restart_grace_in_live_serve_requires_no_active_pressure(self):
        rows=[self.s]+[self.sample(i) for i in range(1,6)]
        with self.assertRaisesRegex(RuntimeError,"Pressure sustained: portal"):
            self.simulate(rows,"serve",ms=[20,20,-1,-1,-1],results=[(True,{})])
        self.assertEqual(self.leases[-3:],[None]*3)
        rows[3]["io_full_us"]=200000
        with self.assertRaisesRegex(RuntimeError,"Emergency stop: portal"):
            self.simulate(rows,"serve",ms=[20,20,-1],results=[(True,{})])
        self.assertEqual(self.leases[-1],None)

    def test_portal_error_details_are_sanitized(self):
        with patch.object(p.http.client,"HTTPConnection") as http:
            c=http.return_value
            response=c.getresponse.return_value
            response.status=503
            details={}
            self.assertEqual(p.portal(details),-1)
            self.assertEqual(details,{"portal_error":"HTTP 503"})
            response.status=200
            response.read.return_value=b""
            self.assertEqual(p.portal(details),-1)
            self.assertEqual(details["portal_error"],"empty body")
            c.request.side_effect=TimeoutError("private")
            self.assertEqual(p.portal(details),-1)
            self.assertEqual(details,{"portal_error":"TimeoutError"})

    def test_finish_rechecks_hub_and_handles_collected_unit(self):
        err=subprocess.CalledProcessError(5,["systemctl","stop"])
        with patch.object(p,"unit_state",side_effect=["loaded","not-found"]), \
             patch.object(p,"run",side_effect=err),patch.object(p,"portal",return_value=-1), \
             patch.object(p,"log") as log:
            self.assertFalse(p.finish("pull"))
            log.assert_called_once_with("stopped",portal_after_stop_ms=-1)
        with patch.object(p,"unit_state",return_value="loaded"),patch.object(p,"run",side_effect=err):
            with self.assertRaises(subprocess.CalledProcessError):p.finish("pull")

    def test_disk_counters_distinguish_unit_from_host_and_handle_reset(self):
        data="8 0 sda 1 2 100 4 5 6 30 8 2 70 11\n8 1 sda1 0 0 0 0 0 0 0 0 0 0 0\n8 16 sdb 1 2 8 4 5 6 40 8 0 12 11"
        with patch.object(Path,"read_text",return_value=data):
            now=p.device_counters(self.devices,{"8:0":{"rbytes":"2048","wbytes":"1024"}})
        self.assertEqual(set(now),{"8:0","8:16"})
        prev={"8:0":dict(read_sectors=50,written_sectors=29,pilot_rbytes=512,pilot_wbytes=4096,
                         in_flight=1,busy_ms=30)}
        delta=p.device_deltas(prev,now)
        self.assertEqual(delta["8:0"],dict(read_sectors=50,written_sectors=1,pilot_rbytes=1536,
                                          in_flight=2,busy_ms=40))
        self.assertEqual(delta["8:16"],{"in_flight":0})

    def test_watchdog_removes_gate_under_pressure_and_aborts_after_three_samples(self):
        with self.assertRaisesRegex(RuntimeError,"Pressure sustained: RAM"):
            self.simulate([self.s]+[self.sample(i,avail_MiB=1950) for i in range(1,4)],"probe")
        self.assertEqual(self.leases,[None]*3)

    def test_one_spike_with_decaying_average_can_finish_pull(self):
        # VPS avg10 and CPU counters. The original log did not include total,
        # so simulate a single stall, followed by no additional stalled time.
        rows=[self.sample(0,.02,ticks=269899229,idle=265106400,wait=354412),
              self.sample(1,19.26,400000,ticks=269901229,idle=265108324,wait=354412),
              self.sample(2,15.77,400000,ticks=269903219,idle=265110264,wait=354415),
              self.sample(3,12.91,400000,ticks=269905200,idle=265112159,wait=354421)]
        for i,avg in enumerate([10.57,8.65,7.08,5.80,4.75],4):
            rows.append(self.sample(i,avg,400000,ticks=269905200+2000*i,idle=265112159+1950*i,wait=354421))
        self.simulate(rows,results=[p.queue.Empty(),p.queue.Empty(),(True,{"status":"success"})])
        self.assertEqual([r["strikes"] for r in self.events[:3]],[1,0,0])
        self.assertEqual([r["iowait_pct"] for r in self.events[1:3]],[.15,.30])
        self.assertEqual(self.events[2]["hold"],"IO recovery")
        self.assertEqual(self.events[-1]["event"],"downloaded")
        self.assertEqual(self.leases,[None]*8)

    def test_real_intervals_stop_even_when_avg10_is_low(self):
        with self.assertRaisesRegex(RuntimeError,"Pressure sustained: IO stalls"):
            self.simulate([self.sample(i,1,i*100000) for i in range(4)])
        self.assertEqual([r["io_full_pct"] for r in self.events],[5,5,5])
        self.assertEqual(self.leases,[None]*3)

    def test_averages_still_block_preflight_and_bound_recovery(self):
        self.assertEqual(p.pressure(self.sample(0,5)),"IO stalls")
        with self.assertRaisesRegex(RuntimeError,"Pressure not cleared in 30s"):
            self.simulate([self.s]+[self.sample(i,5) for i in range(1,17)])
        self.assertEqual(self.events[-1]["hold_s"],30)
        self.assertFalse(any(self.leases))

    def test_other_pressure_still_stops_during_io_recovery(self):
        for key,value,reason in (("swap_out",1,"swap out"),("wait",200,"iowait"),
                                 ("idle",100,"busy"),("psi_mem",1,"memory stalls")):
            rows=[self.s]+[self.sample(i,8,**{key:self.s[key]+i*value}) for i in range(1,4)]
            with self.assertRaisesRegex(RuntimeError,"Pressure sustained: "+reason):
                self.simulate(rows)
        with self.assertRaisesRegex(RuntimeError,"Pressure sustained: portal"):
            self.simulate([self.s]+[self.sample(i,6) for i in range(1,4)],ms=251)

    def test_serve_never_announces_ready_on_stale_pressure(self):
        rows=[self.s,self.sample(1),self.sample(2,12),self.sample(3,8),self.sample(4,4),
              self.sample(5,3,avail_MiB=1300)]
        with self.assertRaisesRegex(RuntimeError,"Emergency stop"):
            self.simulate(rows,"serve",results=[(True,{})])
        self.assertEqual(self.leases,[None,None,None,"a"*64])
        self.assertEqual(self.events[-1]["event"],"READY")

    def test_vps_real_pressure_still_aborts(self):
        # Observed host counters, no customer data or model content.
        rows=[self.sample(i,avg,total,sample_us=ts,ticks=ticks,idle=idle,wait=wait)
              for i,(ts,total,ticks,idle,wait,avg) in enumerate((
                  (271249599798,1373721466,270708753,265901069,357583,.30),
                  (271251621582,1374197333,270710738,265902927,357657,.79),
                  (271253642310,1374735932,270712725,265904682,357854,7.35),
                  (271255666641,1375537097,270714716,265906436,358054,10.36)))]
        with self.assertRaisesRegex(RuntimeError,"Pressure sustained: iowait"):
            self.simulate(rows)
        self.assertEqual([r["io_full_pct"] for r in self.events],[23.537,26.654,39.577])
        self.assertEqual([r["strikes"] for r in self.events],[1,2,3])
        self.assertEqual(self.events[-1]["iowait_pct"],10.05)

    def test_backlog_and_unmetered_pull_are_stopped(self):
        with self.assertRaisesRegex(RuntimeError,"Pending disk"):
            self.simulate([self.s,self.sample(1)],dirty=120*p.MIB,writeback=8*p.MIB)
        self.assertEqual(self.events[-1]["dirty_MiB"],120)
        self.assertEqual(self.events[-1]["writeback_MiB"],8)
        with self.assertRaisesRegex(RuntimeError,"Unmetered pull"):
            self.simulate([self.s,self.sample(1)],dirty=18*p.MIB,traffic=p.MIB)
        with self.assertRaisesRegex(RuntimeError,"No metered download"):
            self.simulate([self.s,self.sample(1)],traffic=0,results=[(True,{"status":"success"})])

    def test_only_pull_uses_launcher_in_same_cgroup(self):
        with patch.object(p,"run") as run:
            p.launch(self.devices,200,1860,"/bin/ollama",True,("/run/launcher.py","/run/report",None))
            self.assertEqual(run.call_args.args[-5:],("/usr/bin/python3","-I","/run/launcher.py","/bin/ollama","/run/report"))
            self.assertIn("--property=User=ollama",run.call_args.args)
            self.assertIn("--property=IOWriteBandwidthMax=/dev/sdb 8388608",run.call_args.args)
            p.launch(self.devices,200,360,"/bin/ollama",False)
            self.assertEqual(run.call_args.args[-2:],("/bin/ollama","serve"))
            self.assertIn("--property=IPAddressDeny=any",run.call_args.args)

    def test_relay_telemetry_requires_correct_local_sender_and_heartbeat(self):
        name=self.cg/"report"
        os.mkfifo(name,0o600)
        rx=os.open(name,os.O_RDONLY|os.O_NONBLOCK)
        self.addCleanup(os.close,rx)
        tx=os.open(name,os.O_WRONLY|os.O_NONBLOCK)
        self.addCleanup(os.close,tx)
        mon=p.PullMonitor(rx,os.getpid())
        with self.assertRaisesRegex(RuntimeError,"unavailable"):mon.read()
        os.write(tx,p.REPORT.pack(os.getpid(),p.time.monotonic_ns(),1048576,0))
        self.assertEqual(mon.read(),dict(relay_MiB=1,relay_denied=0))
        mon.seen-=6_000_000_000
        with self.assertRaisesRegex(RuntimeError,"unavailable"):mon.read()
        os.write(tx,p.REPORT.pack(os.getpid()+1,p.time.monotonic_ns(),1048577,0))
        with self.assertRaisesRegex(RuntimeError,"sender"):mon.read()

    def test_relay_restricts_auth_destination_port_and_public_address(self):
        def header(addr,auth=b"Basic test"):
            return b"CONNECT "+addr+b" HTTP/1.1\r\nProxy-Authorization: "+auth+b"\r\n\r\n"
        for addr in (b"registry.ollama.ai:443",b"cdn.ollama.com:443",b"abc.r2.cloudflarestorage.com:443"):
            self.assertEqual(pull.destination(header(addr),b"Basic test"),addr[:-4].decode())
        for addr in (b"localhost:443",b"127.0.0.1:443",b"registry.ollama.ai:22",b"registry.ollama.ai.other.org:443"):
            with self.assertRaises(ValueError):pull.destination(header(addr),b"Basic test")
        with self.assertRaises(ValueError):pull.destination(header(b"registry.ollama.ai:443"),b"Basic different")
        async def private():
            loop=asyncio.get_running_loop()
            with patch.object(loop,"getaddrinfo",return_value=[(socket.AF_INET,1,6,"",("10.1.2.3",443))]), \
                 patch.object(asyncio,"open_connection") as connect:
                with self.assertRaises(OSError):await pull.connect("registry.ollama.ai")
                connect.assert_not_called()
        asyncio.run(private())

    def test_parallel_downloads_share_one_rate(self):
        async def run():
            relay=pull.Relay()
            parts=4
            size=3*pull.CHUNK
            async def origin(reader,writer):
                writer.write(b"x"*size)
                await writer.drain()
                writer.close()
            backend=await asyncio.start_server(origin,"127.0.0.1",0)
            proxy=await asyncio.start_server(relay.tunnel,"127.0.0.1",0)
            async def endpoint(host):
                return await asyncio.open_connection("127.0.0.1",backend.sockets[0].getsockname()[1])
            async def client():
                reader,writer=await asyncio.open_connection("127.0.0.1",proxy.sockets[0].getsockname()[1])
                writer.write(b"CONNECT registry.ollama.ai:443 HTTP/1.1\r\nProxy-Authorization: "+relay.auth+b"\r\n\r\n")
                await writer.drain()
                self.assertIn(b"200",await reader.readuntil(b"\r\n\r\n"))
                self.assertEqual(await reader.readexactly(size),b"x"*size)
                writer.close()
                await writer.wait_closed()
            async with backend,proxy:
                with patch.object(pull,"connect",side_effect=endpoint):
                    start=asyncio.get_running_loop().time()
                    await asyncio.wait_for(asyncio.gather(*(client() for _ in range(parts))),5)
                    self.assertGreaterEqual(asyncio.get_running_loop().time()-start,parts*size/pull.RATE-.005)
                    self.assertEqual(relay.forwarded,parts*size)
        asyncio.run(run())
