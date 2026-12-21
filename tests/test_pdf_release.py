"""Real git operations, isolated paths. Mock systemd, mount and HTTP on non-production hosts."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"deploy"))
import pdf_release as m


original_layout=m.layout


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.app=base/"app"
        self.app.mkdir()
        self.git=lambda *args:subprocess.check_output(["git","-C",str(self.app),*args],stderr=subprocess.DEVNULL)
        self.git("init","-q","-b","main")
        self.git("config","user.email","fixture@localhost")
        self.git("config","user.name","Test fixture")
        self.git("remote","add","origin","https://github.com/multitek-indo/mekanik.multitekindo.com.git")
        self.file=self.app/"server.js"
        self.file.write_text("before")
        self.git("add","server.js")
        self.git("commit","-qm","before")
        self.old=self.git("rev-parse","HEAD").decode().strip()
        self.file.write_text("after")
        self.git("commit","-qam","after")
        self.target=self.git("rev-parse","HEAD").decode().strip()
        self.git("update-ref","refs/remotes/origin/main",self.target)
        self.git("reset","--keep",self.old)
        self.private=self.app/"private.sqlite"
        self.private.write_bytes(b"live")
        self.manifest=dict(base=self.old,pilot=self.target,tree=self.git("rev-parse",self.target+"^{tree}").decode().strip(),sha256={"server.js":hashlib.sha256(b"after").hexdigest()})
        p=patch.object(m,"manifest",return_value=self.manifest)
        p.start()
        self.addCleanup(p.stop)

        def repo(*args):
            if args[0]=="fetch":
                (self.app/".git"/"FETCH_HEAD").write_text(self.target+"\t\tfixture\n")
                return b""
            return self.git(*args)
        for field,value in dict(BASE=self.old,APP=self.app,DROP=base/"systemd"/"reader.conf",
                                BACKUPS=base/"backup",git=repo).items():
            p=patch.object(m,field,value)
            p.start()
            self.addCleanup(p.stop)
        p=patch.object(m.time,"sleep")
        p.start()
        self.addCleanup(p.stop)
        p=patch.object(m,"active_digest",return_value="a"*64)
        self.active=p.start()
        self.addCleanup(p.stop)
        for field in ("host","health","qa","trusted","ctl","layout"):
            p=patch.object(m,field)
            setattr(self,field,p.start())
            self.addCleanup(p.stop)

    def test_plan_and_wrong_target_are_nonmutating(self):
        m.deploy(False,None)
        with self.assertRaises(RuntimeError):
            m.deploy(True,self.old)
        self.assertEqual(m.rev(),self.old)
        self.ctl.assert_not_called()
        self.assertFalse(m.DROP.exists())

    def test_only_reviewed_files(self):
        m.verify_scope(self.old,self.target,self.manifest)
        self.manifest["sha256"]["server.js"]="0"*64
        with self.assertRaises(RuntimeError):
            m.verify_scope(self.old,self.target,self.manifest)
        self.file.write_text("uncommitted")
        with self.assertRaises(RuntimeError):
            m.deploy(True,self.target)
        self.ctl.assert_not_called()

    def test_roll_forward_dry_rollback_and_rollback(self):
        m.deploy(True,self.target)
        self.assertEqual(self.file.read_text(),"after")
        self.assertEqual(m.DROP.read_bytes(),m.flag("a"*64))
        folder=next(m.BACKUPS.iterdir())
        self.assertTrue((folder/"before.tar").is_file())
        self.private.write_bytes(b"live after deploy")
        m.restore(folder,False)
        self.assertEqual(m.rev(),self.target)
        m.restore(folder,True)
        self.assertEqual(m.rev(),self.old)
        self.assertEqual(self.file.read_text(),"before")
        self.assertFalse(m.DROP.exists())
        self.assertEqual(self.private.read_bytes(),b"live after deploy")

    def test_failed_health_recovers_old_tree(self):
        self.health.side_effect=[None,RuntimeError("bad health"),None]
        with self.assertRaisesRegex(RuntimeError,"bad health"):
            m.deploy(True,self.target)
        self.assertEqual(m.rev(),self.old)
        self.assertFalse(m.DROP.exists())
        self.assertEqual(self.private.read_bytes(),b"live")
        self.health.assert_called_with(self.old,False)

    def test_never_overwrite_operator_changes(self):
        m.deploy(True,self.target)
        folder=next(m.BACKUPS.iterdir())
        m.DROP.write_text("locally edited")
        with self.assertRaisesRegex(RuntimeError,"Drop-in changed"):
            m.restore(folder,True)
        self.assertEqual(m.rev(),self.target)
        self.assertEqual(m.DROP.read_text(),"locally edited")

    def test_live_trial_detaches_without_moving_main_and_recovers(self):
        m.deploy(True,self.target,True)
        self.assertEqual(m.rev("main"),self.old)
        self.assertEqual(m.rev(),self.target)
        self.assertEqual(self.git("branch","--show-current").strip(),b"")
        folder=next(m.BACKUPS.iterdir())
        m.restore(folder,True)
        self.assertEqual(self.git("branch","--show-current").strip(),b"main")
        self.assertEqual(m.rev(),self.old)

    def test_wrong_trial_sha_never_activates(self):
        self.manifest["pilot"]=self.old
        with self.assertRaisesRegex(RuntimeError,"PR #33"):
            m.deploy(True,self.target,True)
        self.ctl.assert_not_called()

    def test_pilot_gate_closed_after_restart_triggers_rollback(self):
        self.active.side_effect=["a"*64,"a"*64,RuntimeError("closed")]
        with self.assertRaisesRegex(RuntimeError,"closed"):
            m.deploy(True,self.target,True)
        self.assertEqual(m.rev(),self.old)
        self.assertFalse(m.DROP.exists())
        self.health.assert_called_with(self.old,False)

    def test_wrong_tree_fails_before_model_and_restart(self):
        self.manifest["tree"]="0"*40
        with self.assertRaisesRegex(RuntimeError,"tree differs"):
            m.deploy(True,self.target,True)
        self.active.assert_not_called()
        self.qa.assert_not_called()
        self.ctl.assert_not_called()

    def test_bad_live_paths_after_activation_trigger_rollback(self):
        self.layout.side_effect=[None,RuntimeError("path mismatch")]
        with self.assertRaisesRegex(RuntimeError,"path mismatch"):
            m.deploy(True,self.target,True)
        self.assertEqual(m.rev(),self.old)
        self.health.assert_called_with(self.old,False)
        self.assertFalse(m.DROP.exists())

    def test_live_layout_rejects_wrong_checkout_and_dirty_files(self):
        with patch.object(m,"inspect_host",return_value={}):
            original_layout()
            self.git("switch","--detach",self.target)
            original_layout(enabled=True)
            self.manifest["tree"]="f"*40
            with self.assertRaisesRegex(RuntimeError,"Installed SHA"):
                original_layout()
            self.git("switch","main")
            self.file.write_text("host edits")
            with self.assertRaisesRegex(RuntimeError,"Tracked changes"):
                original_layout()
