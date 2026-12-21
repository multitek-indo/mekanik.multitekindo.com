"""Offline tests. No calls to the host system manager or an actual model."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deploy"))
import pdf_pilot as p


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

    def simulate(self,rows,op="pull",ms=3,results=None):
        stats=dict(cpu=0,ts=1,ram_MiB=100,high=0,oom=0,rbytes=0,wbytes=0)
        self.events=[]
        self.leases=[]
        def record(name,**fields):
            self.events.append(dict(event=name,**fields))
        with patch.object(p,"usage",return_value=stats),patch.object(p,"host",side_effect=rows), \
             patch.object(p,"portal",return_value=ms),patch.object(p,"gate",side_effect=self.leases.append), \
             patch.object(p,"model",return_value="a"*64),patch.object(p,"log",side_effect=record), \
             patch.object(p.threading,"Thread"),patch.object(p.time,"sleep"), \
             patch.object(p.queue.Queue,"get",side_effect=results or p.queue.Empty()):
            p.supervise(self.cg,self.devices,200,op,5,2)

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
