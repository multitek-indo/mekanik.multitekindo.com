import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, call

spec=importlib.util.spec_from_file_location("deploy_manager",Path(__file__).resolve().parents[1]/"deploy"/"deploy-manager.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class DeploymentManagerTests(unittest.TestCase):
    def test_scope_allowlist(self):
        self.assertEqual(m.changed_modules(["docs/a.md","admin/index.html","scripts/bulk_download.py","scripts/download_range.py","tests/test_x.py","deploy/deploy-manager.py","deploy/qa-bulk-download.sh","index.html","data/i18n.js","package.json"]),["bulk_download.py","download_range.py"])
        for p in ("server.js","scripts/document_pipeline.py","deploy/document-pipeline.service","js/main.js","scripts/unknown.py"):
            with self.subTest(p=p),self.assertRaises(RuntimeError):m.changed_modules([p])

    def test_plan_is_nonmutating(self):
        with patch.object(m,"preflight",return_value=["bulk_download.py"]),patch.object(m,"blob",return_value=b"pass\n"),patch.object(m,"ctl") as ctl,patch.object(m,"backup") as backup,patch.object(m,"atomic_module") as install:
            m.deploy("old","tested","new")
            ctl.assert_not_called();backup.assert_not_called();install.assert_not_called()

    def test_drain_timeout_restores_scheduler(self):
        with patch.object(m,"preflight",return_value=[]),patch.object(m,"ctl") as ctl,patch.object(m,"drain",side_effect=RuntimeError("busy")),patch.object(m,"backup") as backup,patch.object(m,"git") as git,patch.object(m,"active"):
            with self.assertRaisesRegex(RuntimeError,"busy"):m.deploy("old","tested","new",True)
            self.assertEqual(ctl.call_args_list,[call("stop",m.TIMER),call("start",m.TIMER)])
            backup.assert_not_called();git.assert_not_called()

    def test_pre_activation_failure_rolls_back_code(self):
        with patch.object(m,"preflight",return_value=["bulk_download.py"]),patch.object(m,"blob",return_value=b"pass\n"),patch.object(m,"drain"),patch.object(m,"gtext",side_effect=["old","","new"]),patch.object(m,"ctl") as ctl,patch.object(m,"backup",return_value=Path("/fixture")),patch.object(m,"git"),patch.object(m,"atomic_module",side_effect=RuntimeError("install error")),patch.object(m,"restore_code") as restore,patch.object(m,"active"):
            with self.assertRaisesRegex(RuntimeError,"install error"):m.deploy("old","tested","new",True)
            restore.assert_called_once_with("old","new",["bulk_download.py"],Path("/fixture"))
            self.assertEqual(ctl.call_args_list[-1],call("start",m.TIMER))
            self.assertNotIn(call("start","--no-block",m.PIPE),ctl.call_args_list)

    def test_post_activation_failure_does_not_restore_old_state(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for n in m.MODULES:(root/n).write_bytes(b"pass\n")
            with patch.object(m,"LIB",root),patch.object(m,"preflight",return_value=[]),patch.object(m,"blob",return_value=b"pass\n"),patch.object(m,"drain"),patch.object(m,"gtext",side_effect=["old","","new"]),patch.object(m,"ctl") as ctl,patch.object(m,"backup",return_value=root),patch.object(m,"git"),patch.object(m,"check_health"),patch.object(m,"active",side_effect=RuntimeError("service error")),patch.object(m,"restore_code") as restore:
                with self.assertRaisesRegex(RuntimeError,"service error"):m.deploy("old","tested","new",True)
                restore.assert_not_called()
                self.assertEqual(ctl.call_args_list[-1],call("stop",m.TIMER))

    def test_rollback_failure_holds_scheduler(self):
        with patch.object(m,"preflight",return_value=["bulk_download.py"]),patch.object(m,"blob",return_value=b"pass\n"),patch.object(m,"drain"),patch.object(m,"gtext",side_effect=["old","","new"]),patch.object(m,"ctl") as ctl,patch.object(m,"backup",return_value=Path("/fixture")),patch.object(m,"git"),patch.object(m,"atomic_module",side_effect=RuntimeError("install error")),patch.object(m,"restore_code",side_effect=RuntimeError("rollback error")):
            with self.assertRaisesRegex(RuntimeError,"rollback error"):m.deploy("old","tested","new",True)
            self.assertEqual(ctl.call_args_list[-1],call("stop",m.TIMER))
            self.assertNotIn(call("start",m.TIMER),ctl.call_args_list)

    def test_explicit_recovery_worker_scope(self):
        self.assertEqual(m.changed_modules(["scripts/document_pipeline.py"],True),["document_pipeline.py"])
        with self.assertRaises(RuntimeError):m.changed_modules(["scripts/document_health.py"],True)
        with self.assertRaises(RuntimeError):m.changed_modules(["deploy/document-pipeline.service"],True)
