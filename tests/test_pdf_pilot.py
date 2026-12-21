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
                    ticks=1000,idle=950,wait=0,swap_out=0)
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
            s=dict(self.s,ticks=1100,idle=1040)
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

    def test_watchdog_removes_gate_under_pressure_and_aborts_after_three_samples(self):
        s=dict(self.s,avail_MiB=1950)
        stats=dict(cpu=0,ts=1,ram_MiB=100,high=0,oom=0,rbytes=0,wbytes=0)
        with patch.object(p,"usage",return_value=stats),patch.object(p,"host",return_value=s), \
             patch.object(p,"portal",return_value=3),patch.object(p,"gate") as gate, \
             patch.object(p,"model",return_value="a"*64),patch.object(p,"log"), \
             patch.object(p.queue.Queue,"get",side_effect=p.queue.Empty()),patch.object(p,"inference",return_value={}):
            with self.assertRaisesRegex(RuntimeError,"Pressure sustained"):
                p.supervise(self.cg,self.devices,200,"probe",5,2)
            self.assertEqual(gate.call_count,3)
            gate.assert_called_with(None)
